OPENQASM 2.0;
include "qelib1.inc";
// three CNOTs on five qubits
qreg q[5];
h q[2];
h q[0];
cx q[2],q[3];
cx q[0],q[1];
cx q[1],q[4];
