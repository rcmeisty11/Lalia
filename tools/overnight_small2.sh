#!/bin/zsh
# Overnight chain (1 Dec 2026): pre-tag the 9 new teacher services with lora-4, re-export the teacher
# pool, train small-2, score it on both test services. Each step logs to ~/Lalia/LaliaData/models/small-2-chain.log.
set -u
cd "$(dirname "$0")"
L=~/Lalia/LaliaData/models/small-2-chain.log
say() { echo "$(date '+%H:%M:%S') $*" >> $L; }

say "pre-tag start"
.venv/bin/python teacher_pretag.py >> ~/Lalia/LaliaData/models/small-2-pretag.log 2>&1
say "pre-tag exit $?"

say "export start"
.venv/bin/python export_dataset.py --teacher >> ~/Lalia/LaliaData/models/small-2-export.log 2>&1
say "export exit $? ; $(tail -2 ~/Lalia/LaliaData/models/small-2-export.log | tr '\n' ' ')"

say "train start"
.venv/bin/python train_lora.py --name small-2 --base small --full --teacher --test 9CiA4NqtVI4 \
    --batch 8 --epochs 3.5 --lr 1e-5 --speed 0.1 > ~/Lalia/LaliaData/models/small-2.log 2>&1
say "train exit $? ; $(grep 'validation loss after' ~/Lalia/LaliaData/models/small-2.log)"

for r in dc4SWAuP0tk 9CiA4NqtVI4; do
  say "score $r"
  .venv/bin/python eval_model.py ~/Lalia/LaliaData/work/*$r* --model ~/Lalia/LaliaData/models/small-2 \
      > ~/Lalia/LaliaData/models/small-2-eval-$r.log 2>&1
done
say "CHAIN DONE"
