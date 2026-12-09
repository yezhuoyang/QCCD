"""Fault-tolerant Hamiltonian simulation: the library behind the website's section of that name.

  hamiltonian  concrete Hamiltonians as Pauli sums, their parallel Trotter groups, exact error
  bicycle      self-dual bivariate bicycle ("bicycle chain") codes, Xu et al. arXiv:2510.06159
  star         parallel STAR injection on those codes, Ismail et al. (2026)
  gf2          the linear algebra over GF(2) the checks are made of

Every number the section shows about a code, a schedule or an injection is computed here and
tested in tests/test_hamsim.py; numbers quoted from a paper are marked as quoted.
"""
