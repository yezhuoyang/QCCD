OPENQASM 2.0;
include "qelib1.inc";
// a CNOT from q[0] to q[2], with a phase on q[1] between them
qreg q[3];
h q[1];
t q[1];
h q[0];
cx q[0],q[2];
tdg q[1];
