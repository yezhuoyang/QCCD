title a folded program on the gadget town
floorplan "fullstack"
gate when_m8 p0:
  prep l0 Y
  ppm Z p0 Z l0 -> o1
  se p0 3
  se l0 3
  decode p0 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o2: z p0
  z p0
gate when_m42 p0:
  prep l0 Y
  ppm Z p0 Z l0 -> o1
  se p0 3
  se l0 3
  decode p0 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o2: z p0
gate when_m46 p0:
  prep l0 Y
  ppm Z p0 Z l0 -> o1
  se p0 3
  se l0 3
  decode p0 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o2: z p0
gate when_m50 p0:
  prep l0 Y
  ppm Z p0 Z l0 -> o1
  se p0 3
  se l0 3
  decode p0 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o2: z p0
gate when_m54 p0 p1:
  prep l0 Y
  ppm Z p0 Z p1 Z l0 -> o1
  se p0 3
  se p1 3
  se l0 3
  decode p0 p1 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o1: z p1
  if o2: z p0
  if o2: z p1
gate when_m60 p0 p1:
  prep l0 Y
  ppm Z p0 Z p1 Z l0 -> o1
  se p0 3
  se p1 3
  se l0 3
  decode p0 p1 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o1: z p1
  if o2: z p0
  if o2: z p1
gate when_m66 p0 p1:
  prep l0 Y
  ppm Z p0 Z p1 Z l0 -> o1
  se p0 3
  se p1 3
  se l0 3
  decode p0 p1 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o1: z p1
  if o2: z p0
  if o2: z p1
gate when_m72 p0 p1 p2:
  prep l0 Y
  ppm Z p0 Z p1 Z p2 Z l0 -> o1
  se p0 3
  se p1 3
  se p2 3
  se l0 3
  decode p0 p1 p2 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o1: z p1
  if o1: z p2
  if o2: z p0
  if o2: z p1
  if o2: z p2
gate when_m86 p0:
  prep l0 Y
  ppm Z p0 Z l0 -> o1
  se p0 3
  se l0 3
  decode p0 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o2: z p0
gate when_m90 p0:
  prep l0 Y
  ppm Z p0 Z l0 -> o1
  se p0 3
  se l0 3
  decode p0 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o2: z p0
gate when_m94 p0:
  prep l0 Y
  ppm Z p0 Z l0 -> o1
  se p0 3
  se l0 3
  decode p0 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o2: z p0
gate when_m98 p0 p1:
  prep l0 Y
  ppm Z p0 Z p1 Z l0 -> o1
  se p0 3
  se p1 3
  se l0 3
  decode p0 p1 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o1: z p1
  if o2: z p0
  if o2: z p1
gate when_m104 p0 p1:
  prep l0 Y
  ppm Z p0 Z p1 Z l0 -> o1
  se p0 3
  se p1 3
  se l0 3
  decode p0 p1 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o1: z p1
  if o2: z p0
  if o2: z p1
gate when_m110 p0 p1:
  prep l0 Y
  ppm Z p0 Z p1 Z l0 -> o1
  se p0 3
  se p1 3
  se l0 3
  decode p0 p1 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o1: z p1
  if o2: z p0
  if o2: z p1
gate when_m116 p0 p1 p2:
  prep l0 Y
  ppm Z p0 Z p1 Z p2 Z l0 -> o1
  se p0 3
  se p1 3
  se p2 3
  se l0 3
  decode p0 p1 p2 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o1: z p1
  if o1: z p2
  if o2: z p0
  if o2: z p1
  if o2: z p2
gate when_m31 p0:
  prep l0 Y
  ppm Z p0 Z l0 -> o1
  se p0 3
  se l0 3
  decode p0 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o2: z p0
  z p0
gate when_m140 p0:
  prep l0 Y
  ppm Z p0 Z l0 -> o1
  se p0 3
  se l0 3
  decode p0 l0
  read l0 X -> o2
  decode l0
  if o1: z p0
  if o2: z p0
gate when_m8_2 p0:
  inject l0
  x l0
  ppm Z p0 Z l0 -> o1
  se p0 3
  se l0 3
  decode p0 l0
  read l0 X -> o2
  decode l0
  if o2: z p0
  if o1: when_m140 p0
  prep l3 Y
  ppm Z p0 Z l3 -> o4
  se p0 3
  se l3 3
  decode p0 l3
  read l3 X -> o5
  decode l3
  if o4: z p0
  if o5: z p0
  z p0
prep q0 Z
prep q1 Z
prep q2 Z
prep q3 Z
prep q4 Z
prep q5 Z
prep q6 Z
x q3
prep a0 Y
ppm Z q4 Z a0 -> m0
se q4 3
se a0 3
decode q4 a0
read a0 X -> m1
decode a0
if m0: z q4
if m1: z q4
prep a1 Y
ppm X q4 Z a1 -> m2
se q4 3
se a1 3
decode q4 a1
read a1 X -> m3
decode a1
if m2: x q4
if m3: x q4
z q4
prep a2 Y
ppm X q4 Z a2 -> m4
se q4 3
se a2 3
decode q4 a2
read a2 X -> m5
decode a2
if m4: x q4
if m5: x q4
prep a3 Y
ppm Z q4 Z a3 -> m6
se q4 3
se a3 3
decode q4 a3
read a3 X -> m7
decode a3
if m6: z q4
if m7: z q4
read q4 Z -> m8
decode q4
prep a4 Y
ppm Z q5 Z a4 -> m9
se q5 3
se a4 3
decode q5 a4
read a4 X -> m10
decode a4
if m9: z q5
if m10: z q5
prep a5 Y
ppm X q5 Z a5 -> m11
se q5 3
se a5 3
decode q5 a5
read a5 X -> m12
decode a5
if m11: x q5
if m12: x q5
prep a6 Y
ppm Z q5 X q0 Z a6 -> m13
se q5 3
se q0 3
se a6 3
decode q5 q0 a6
read a6 X -> m14
decode a6
if m13: z q5
if m13: x q0
if m14: z q5
if m14: x q0
prep a7 Y
ppm X q0 Z a7 -> m15
se q0 3
se a7 3
decode q0 a7
read a7 X -> m16
decode a7
if m15: x q0
if m16: x q0
x q0
prep a8 Y
ppm Z q5 X q2 Z a8 -> m17
se q5 3
se q2 3
se a8 3
decode q5 q2 a8
read a8 X -> m18
decode a8
if m17: z q5
if m17: x q2
if m18: z q5
if m18: x q2
prep a9 Y
ppm Z q5 Z a9 -> m19
se q5 3
se a9 3
decode q5 a9
read a9 X -> m20
decode a9
if m19: z q5
if m20: z q5
z q5
prep a10 Y
ppm X q2 Z a10 -> m21
se q2 3
se a10 3
decode q2 a10
read a10 X -> m22
decode a10
if m21: x q2
if m22: x q2
x q2
if m8: when_m8 q5
prep a12 Y
ppm Z q5 Z a12 -> m25
se q5 3
se a12 3
decode q5 a12
read a12 X -> m26
decode a12
if m25: z q5
if m26: z q5
prep a13 Y
ppm X q5 Z a13 -> m27
se q5 3
se a13 3
decode q5 a13
read a13 X -> m28
decode a13
if m27: x q5
if m28: x q5
prep a14 Y
ppm Z q5 Z a14 -> m29
se q5 3
se a14 3
decode q5 a14
read a14 X -> m30
decode a14
if m29: z q5
if m30: z q5
read q5 Z -> m31
decode q5
prep a15 Y
ppm Z q6 Z a15 -> m32
se q6 3
se a15 3
decode q6 a15
read a15 X -> m33
decode a15
if m32: z q6
if m33: z q6
prep a16 Y
ppm X q6 Z a16 -> m34
se q6 3
se a16 3
decode q6 a16
read a16 X -> m35
decode a16
if m34: x q6
if m35: x q6
prep a17 Y
ppm Z q3 X q0 Z a17 -> m36
se q3 3
se q0 3
se a17 3
decode q3 q0 a17
read a17 X -> m37
decode a17
if m36: z q3
if m36: x q0
if m37: z q3
if m37: x q0
prep a18 Y
ppm X q0 Z a18 -> m38
se q0 3
se a18 3
decode q0 a18
read a18 X -> m39
decode a18
if m38: x q0
if m39: x q0
x q0
prep a19 Y
ppm X q3 Z a19 -> m40
se q3 3
se a19 3
decode q3 a19
read a19 X -> m41
decode a19
if m40: x q3
if m41: x q3
z q3
inject a20
x a20
ppm Z q6 Z a20 -> m42
se q6 3
se a20 3
decode q6 a20
read a20 X -> m43
decode a20
if m43: z q6
if m42: when_m42 q6
inject a22
x a22
ppm Z q0 Z a22 -> m46
se q0 3
se a22 3
decode q0 a22
read a22 X -> m47
decode a22
if m47: z q0
if m46: when_m46 q0
inject a24
x a24
ppm Z q3 Z a24 -> m50
se q3 3
se a24 3
decode q3 a24
read a24 X -> m51
decode a24
if m51: z q3
if m50: when_m50 q3
inject a26
x a26
ppm Z q6 Z q0 Z a26 -> m54
se q6 3
se q0 3
se a26 3
decode q6 q0 a26
read a26 X -> m55
decode a26
if m55: z q6
if m55: z q0
if m54: when_m54 q6 q0
prep a28 Y
ppm Z q6 Z q0 Z a28 -> m58
se q6 3
se q0 3
se a28 3
decode q6 q0 a28
read a28 X -> m59
decode a28
if m58: z q6
if m58: z q0
if m59: z q6
if m59: z q0
z q6
z q0
inject a29
x a29
ppm Z q6 Z q3 Z a29 -> m60
se q6 3
se q3 3
se a29 3
decode q6 q3 a29
read a29 X -> m61
decode a29
if m61: z q6
if m61: z q3
if m60: when_m60 q6 q3
prep a31 Y
ppm Z q6 Z q3 Z a31 -> m64
se q6 3
se q3 3
se a31 3
decode q6 q3 a31
read a31 X -> m65
decode a31
if m64: z q6
if m64: z q3
if m65: z q6
if m65: z q3
z q6
z q3
inject a32
x a32
ppm Z q0 Z q3 Z a32 -> m66
se q0 3
se q3 3
se a32 3
decode q0 q3 a32
read a32 X -> m67
decode a32
if m67: z q0
if m67: z q3
if m66: when_m66 q0 q3
prep a34 Y
ppm Z q0 Z q3 Z a34 -> m70
se q0 3
se q3 3
se a34 3
decode q0 q3 a34
read a34 X -> m71
decode a34
if m70: z q0
if m70: z q3
if m71: z q0
if m71: z q3
z q0
z q3
inject a35
x a35
ppm Z q6 Z q0 Z q3 Z a35 -> m72
se q6 3
se q0 3
se q3 3
se a35 3
decode q6 q0 q3 a35
read a35 X -> m73
decode a35
if m73: z q6
if m73: z q0
if m73: z q3
if m72: when_m72 q6 q0 q3
prep a37 Y
ppm X q3 Z a37 -> m76
se q3 3
se a37 3
decode q3 a37
read a37 X -> m77
decode a37
if m76: x q3
if m77: x q3
prep a38 Y
ppm Z q3 X q0 Z a38 -> m78
se q3 3
se q0 3
se a38 3
decode q3 q0 a38
read a38 X -> m79
decode a38
if m78: z q3
if m78: x q0
if m79: z q3
if m79: x q0
x q0
prep a39 Y
ppm Z q2 X q1 Z a39 -> m80
se q2 3
se q1 3
se a39 3
decode q2 q1 a39
read a39 X -> m81
decode a39
if m80: z q2
if m80: x q1
if m81: z q2
if m81: x q1
prep a40 Y
ppm X q1 Z a40 -> m82
se q1 3
se a40 3
decode q1 a40
read a40 X -> m83
decode a40
if m82: x q1
if m83: x q1
x q1
prep a41 Y
ppm X q2 Z a41 -> m84
se q2 3
se a41 3
decode q2 a41
read a41 X -> m85
decode a41
if m84: x q2
if m85: x q2
z q2
inject a42
x a42
ppm Z q6 Z a42 -> m86
se q6 3
se a42 3
decode q6 a42
read a42 X -> m87
decode a42
if m87: z q6
if m86: when_m86 q6
inject a44
x a44
ppm Z q1 Z a44 -> m90
se q1 3
se a44 3
decode q1 a44
read a44 X -> m91
decode a44
if m91: z q1
if m90: when_m90 q1
inject a46
x a46
ppm Z q2 Z a46 -> m94
se q2 3
se a46 3
decode q2 a46
read a46 X -> m95
decode a46
if m95: z q2
if m94: when_m94 q2
inject a48
x a48
ppm Z q6 Z q1 Z a48 -> m98
se q6 3
se q1 3
se a48 3
decode q6 q1 a48
read a48 X -> m99
decode a48
if m99: z q6
if m99: z q1
if m98: when_m98 q6 q1
prep a50 Y
ppm Z q6 Z q1 Z a50 -> m102
se q6 3
se q1 3
se a50 3
decode q6 q1 a50
read a50 X -> m103
decode a50
if m102: z q6
if m102: z q1
if m103: z q6
if m103: z q1
z q6
z q1
inject a51
x a51
ppm Z q6 Z q2 Z a51 -> m104
se q6 3
se q2 3
se a51 3
decode q6 q2 a51
read a51 X -> m105
decode a51
if m105: z q6
if m105: z q2
if m104: when_m104 q6 q2
prep a53 Y
ppm Z q6 Z q2 Z a53 -> m108
se q6 3
se q2 3
se a53 3
decode q6 q2 a53
read a53 X -> m109
decode a53
if m108: z q6
if m108: z q2
if m109: z q6
if m109: z q2
z q6
z q2
inject a54
x a54
ppm Z q1 Z q2 Z a54 -> m110
se q1 3
se q2 3
se a54 3
decode q1 q2 a54
read a54 X -> m111
decode a54
if m111: z q1
if m111: z q2
if m110: when_m110 q1 q2
prep a56 Y
ppm Z q1 Z q2 Z a56 -> m114
se q1 3
se q2 3
se a56 3
decode q1 q2 a56
read a56 X -> m115
decode a56
if m114: z q1
if m114: z q2
if m115: z q1
if m115: z q2
z q1
z q2
inject a57
x a57
ppm Z q6 Z q1 Z q2 Z a57 -> m116
se q6 3
se q1 3
se q2 3
se a57 3
decode q6 q1 q2 a57
read a57 X -> m117
decode a57
if m117: z q6
if m117: z q1
if m117: z q2
if m116: when_m116 q6 q1 q2
prep a59 Y
ppm X q2 Z a59 -> m120
se q2 3
se a59 3
decode q2 a59
read a59 X -> m121
decode a59
if m120: x q2
if m121: x q2
prep a60 Y
ppm Z q2 X q1 Z a60 -> m122
se q2 3
se q1 3
se a60 3
decode q2 q1 a60
read a60 X -> m123
decode a60
if m122: z q2
if m122: x q1
if m123: z q2
if m123: x q1
x q1
prep a61 Y
ppm Z q6 X q0 Z a61 -> m124
se q6 3
se q0 3
se a61 3
decode q6 q0 a61
read a61 X -> m125
decode a61
if m124: z q6
if m124: x q0
if m125: z q6
if m125: x q0
prep a62 Y
ppm Z q6 X q1 Z a62 -> m126
se q6 3
se q1 3
se a62 3
decode q6 q1 a62
read a62 X -> m127
decode a62
if m126: z q6
if m126: x q1
if m127: z q6
if m127: x q1
z q6
prep a63 Y
ppm Z q6 X q2 Z a63 -> m128
se q6 3
se q2 3
se a63 3
decode q6 q2 a63
read a63 X -> m129
decode a63
if m128: z q6
if m128: x q2
if m129: z q6
if m129: x q2
prep a64 Y
ppm X q2 Z a64 -> m130
se q2 3
se a64 3
decode q2 a64
read a64 X -> m131
decode a64
if m130: x q2
if m131: x q2
x q2
prep a65 Y
ppm Z q6 X q3 Z a65 -> m132
se q6 3
se q3 3
se a65 3
decode q6 q3 a65
read a65 X -> m133
decode a65
if m132: z q6
if m132: x q3
if m133: z q6
if m133: x q3
prep a66 Y
ppm Z q6 Z a66 -> m134
se q6 3
se a66 3
decode q6 a66
read a66 X -> m135
decode a66
if m134: z q6
if m135: z q6
z q6
prep a67 Y
ppm X q3 Z a67 -> m136
se q3 3
se a67 3
decode q3 a67
read a67 X -> m137
decode a67
if m136: x q3
if m137: x q3
x q3
if m31: when_m31 q6
if m8: when_m8_2 q6
prep a72 Y
ppm Z q6 Z a72 -> m146
se q6 3
se a72 3
decode q6 a72
read a72 X -> m147
decode a72
if m146: z q6
if m147: z q6
prep a73 Y
ppm X q6 Z a73 -> m148
se q6 3
se a73 3
decode q6 a73
read a73 X -> m149
decode a73
if m148: x q6
if m149: x q6
prep a74 Y
ppm Z q6 Z a74 -> m150
se q6 3
se a74 3
decode q6 a74
read a74 X -> m151
decode a74
if m150: z q6
if m151: z q6
read q6 Z -> m152
decode q6
