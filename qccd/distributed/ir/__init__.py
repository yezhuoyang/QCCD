"""The two programs between a circuit and the hardware of a distributed machine.

    circuit (.qasm)  ->  distributed circuit (.dqc)  ->  unit programs (.net)  ->  hardware

and above the circuit, for a quantum simulation, a Hamiltonian (.ham).

`hamiltonian` writes the product formula's circuit and checks it against the Hamiltonian
`program`     both languages: text, statements, and the lowering from the first to the second
`distribute`  writes the distributed circuit for a machine whose units, links and factories are fixed
`check`       runs the unit programs and holds each program against the one above it
`route`       where a unit's ions go between its pulses
`native`      compiles each unit's program to shuttling and pulses, and plays them on one clock
`readback`    reads the finished hardware program back as events, and simulates it
`proof`       hands circuit, distributed circuit and hardware run to the Lean checker (`lean/`)
`case`        a circuit compiled this way, or a run recorded before these programs existed
`archive`     a case as one file, and the commands `compile` and `verify`
`page`        the layers of the design page
`web`         the checker the page runs in the reader's browser

`program`, `matrices`, `distribute`, `check`, `hamiltonian`, `page` and `web` need nothing outside
the standard library to check texts: that is what the browser has.
"""
