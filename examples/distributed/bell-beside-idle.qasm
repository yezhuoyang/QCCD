OPENQASM 2.0;
include "qelib1.inc";
// a Bell state beside two qubits that take no part
qreg q[4];
h q[0];
cx q[0],q[1];
h q[2];
