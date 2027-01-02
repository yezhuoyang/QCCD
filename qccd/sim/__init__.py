"""Exact simulation of the circuit a hardware program executes, in pure Python.

    circuit     the quantum circuit a TSIR program executes, read off its gate, measure
                and reset instructions in order (transport and cooling are not gates)
    tableau     a stabilizer tableau whose signs are symbolic in the measurement record,
                so one run covers every outcome; stabilizer flows are read off a Choi state
    statevec    a sparse state vector for the few non-Clifford circuits (the T factory)
    pulses      what one gate of a program does to a stabilizer state, written as stim's gates

Nothing here imports another part of `qccd`.  Who uses it: `qccd.gadget.logic` (is a gadget
what it promises?), `qccd.distributed` (does a distributed run compute the source circuit?)
and `qccd.qec` (the noisy circuit of a program).
"""
