OPENQASM 2.0;
include "qelib1.inc";
// a CNOT from q[0] to q[2] through q[1], which is left as it was
qreg q[3];
cx q[0],q[1];
cx q[1],q[2];
cx q[0],q[1];
cx q[1],q[2];
