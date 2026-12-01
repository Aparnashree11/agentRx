"""Card 2 (classical learned): LoRA fine-tune t5-small as a paraphraser.

Trains on public PAWS paraphrase pairs (label==1) plus a small hand-checked
tau-style seed set, so the model learns to reword while preserving meaning. The
resulting adapter is used by gen_classical_t5.py to produce Class B variants.

No API / Copilot credits: runs locally on CPU/MPS. t5-small is 60M params.

Usage:
  python train_t5_lora.py --out ../t5_out [--pairs 6000] [--epochs 2] [--seed-file ../data/tau_paraphrase_seed.jsonl]
"""
import argparse
import json
import os

import torch
from datasets import Dataset, load_dataset
from peft import LoraConfig, TaskType, get_peft_model
from transformers import (AutoTokenizer, AutoModelForSeq2SeqLM,
                          DataCollatorForSeq2Seq, Seq2SeqTrainer,
                          Seq2SeqTrainingArguments)

BASE = "t5-small"
PREFIX = "paraphrase: "
MAXLEN = 96


def build_pairs(n_pairs, seed_file):
    paws = load_dataset("google-research-datasets/paws", "labeled_final", split="train")
    paws = paws.filter(lambda x: x["label"] == 1)
    if n_pairs and n_pairs < len(paws):
        paws = paws.shuffle(seed=0).select(range(n_pairs))
    src = [PREFIX + s for s in paws["sentence1"]]
    tgt = list(paws["sentence2"])
    if seed_file and os.path.exists(seed_file):
        seeds = [json.loads(l) for l in open(seed_file) if l.strip()]
        # upweight the hand-checked tau-style pairs so they are seen often
        for _ in range(20):
            src += [PREFIX + p["source"] for p in seeds]
            tgt += [p["target"] for p in seeds]
        print(f"added {len(seeds)} seed pairs x20")
    print(f"training pairs: {len(src)}")
    return Dataset.from_dict({"src": src, "tgt": tgt})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--pairs", type=int, default=6000)
    ap.add_argument("--epochs", type=float, default=2.0)
    ap.add_argument("--seed-file", default=os.path.join(os.path.dirname(__file__), "..", "data", "tau_paraphrase_seed.jsonl"))
    args = ap.parse_args()

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    print("device:", device)

    tok = AutoTokenizer.from_pretrained(BASE)
    model = AutoModelForSeq2SeqLM.from_pretrained(BASE)
    lora = LoraConfig(task_type=TaskType.SEQ_2_SEQ_LM, r=16, lora_alpha=32,
                      lora_dropout=0.05, target_modules=["q", "v"])
    model = get_peft_model(model, lora)
    model.print_trainable_parameters()

    ds = build_pairs(args.pairs, args.seed_file)

    def tok_fn(b):
        x = tok(b["src"], max_length=MAXLEN, truncation=True)
        y = tok(text_target=b["tgt"], max_length=MAXLEN, truncation=True)
        x["labels"] = y["input_ids"]
        return x

    ds = ds.map(tok_fn, batched=True, remove_columns=ds.column_names)
    collator = DataCollatorForSeq2Seq(tok, model=model)

    targs = Seq2SeqTrainingArguments(
        output_dir=args.out + "_ckpt", num_train_epochs=args.epochs,
        per_device_train_batch_size=16, learning_rate=3e-4,
        logging_steps=50, save_strategy="no", report_to=[],
        fp16=False, bf16=False, use_cpu=(device == "cpu"))
    Seq2SeqTrainer(model=model, args=targs, train_dataset=ds,
                   data_collator=collator).train()

    os.makedirs(args.out, exist_ok=True)
    model.save_pretrained(args.out)
    tok.save_pretrained(args.out)
    print("saved adapter ->", args.out)


if __name__ == "__main__":
    main()
