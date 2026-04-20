PY := python3

ASM       := $(PY) assembler/rvxas.py
SIM       := $(PY) simulator/rvxsim.py
COMPARE   := $(PY) scripts/compare.py

SELFTEST_SRC := benchmarks/selftest.s
SELFTEST_OBJ := benchmarks/selftest.rvxb

.PHONY: all selftest smoke bench clean install uninstall

all: selftest smoke bench

selftest:
	$(ASM) --selftest
	$(SIM) --selftest

smoke: $(SELFTEST_OBJ)
	$(SIM) $(SELFTEST_OBJ)

$(SELFTEST_OBJ): $(SELFTEST_SRC)
	$(ASM) $(SELFTEST_SRC) -o $(SELFTEST_OBJ)

bench:
	$(COMPARE)

clean:
	find . -name '*.rvxb' -delete
	find . -type d -name '__pycache__' -exec rm -rf {} +
	rm -rf /tmp/rvx-compare-*

install:
	$(PY) -m pip install -e .

uninstall:
	$(PY) -m pip uninstall -y riscv-x
