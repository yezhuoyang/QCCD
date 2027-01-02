"""Logic verification: what a gadget's ions compute, checked exactly.

The hardware verifier proves a leaf's program is something a QCCD machine can run.  This
package proves the program computes what the gadget promises, in pure Python (the site
builds with the standard library alone).  The circuit a program executes and the two exact
simulators are `qccd.sim`; here are the pieces that judge a gadget with them:

    faults      Pauli-frame propagation of every single circuit fault at once, and the
                search for the fewest faults that flip a logical observable unseen
    spec        a gadget op's specification as stabilizer flows, and the check that the
                flows hold and pin the channel down completely
    experiment  the reference experiment that measures a gadget's fault distance: ideal
                encoders in front, the gadget with every fault location live, ideal
                decoders behind
"""
