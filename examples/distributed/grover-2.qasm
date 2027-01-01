OPENQASM 2.0;
include "qelib1.inc";
// Grover search over four strings, marking 11.  One round finds it with certainty.
qreg q[2];
h q[0];
h q[1];
// the oracle: 11 changes sign
cz q[0],q[1];
// the reflection about the average
h q[0];
h q[1];
x q[0];
x q[1];
cz q[0],q[1];
x q[0];
x q[1];
h q[0];
h q[1];
