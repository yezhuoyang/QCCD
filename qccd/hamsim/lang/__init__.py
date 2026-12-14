"""The languages of a fault-tolerant Hamiltonian simulation, one per layer a person writes.

    ham      the Hamiltonian, LaTeX-style: a lattice, couplings, H as a sum of Pauli products, what to evolve
    logical  the logical circuit, QASM-style: instructions on whole code blocks, only those the code performs
    qec      the code and its protocols: how each logical instruction is lowered to physical steps, and
             what it claims to implement (checked, not trusted)
    compile  ham -> logical (the product formula on a design) and logical -> gates (OpenQASM)
    stack    the three texts together: every check, and the links a page lights between their lines
    web      the checker as a page calls it

docs/hamsim-languages.md is the reference; `python -m qccd.hamsim` runs them from a terminal.
"""
