OPENQASM 2.0;
include "qelib1.inc";
// a CNOT from a qubit with a phase, through q[4], beside a CNOT from q[2] to q[3]
qreg q[5];
h q[0];
t q[0];
h q[2];
cx q[0],q[4];
cx q[4],q[1];
cx q[0],q[4];
cx q[4],q[1];
cx q[2],q[3];
