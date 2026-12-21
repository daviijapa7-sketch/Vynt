#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
for t in test_alpha.py test_a2.py test_a3.py test_a4.py test_a5.py test_a6.py test_a7.py test_a8.py test_a9.py test_b1.py test_b1_gate.py test_b2.py test_b2_media_load.py; do
  python "$t"
done
