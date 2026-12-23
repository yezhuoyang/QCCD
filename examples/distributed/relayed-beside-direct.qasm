OPENQASM 2.0;
include "qelib1.inc";
// a CNOT from q[0] to q[1] through q[4], beside a CNOT from q[2] to q[3]
qreg q[5];
cx q[0],q[4];
cx q[4],q[1];
cx q[0],q[4];
cx q[4],q[1];
cx q[2],q[3];
