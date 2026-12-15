"""The People page: who takes part in the project.  Pure data; edit the lists.

Every entry is one card on `site/people/`.  `role` is one line, `about` one or two
sentences, `links` a mapping of label to URL, `photo` a file in `static/people/` (a
square head-and-shoulders crop; a card without one shows `static/people/blank.svg`).  Add a
person by adding a dict; groups are rendered in the order of GROUPS, and a person whose
`group` names none of them is shown under the last one.  The institutions are the footer's
leads and funders, then the places the project's contributors are based.

Photos: John's is his own; Jens Palsberg's is from his UCLA Samueli profile, Hartmut Häffner's
and Ke Sun's from the Häffner group's members page (ions.berkeley.edu/members);
Alexander Knapen's photo and bio (his own words, 2026-12-14) from him and his homepage (aknapen.github.io).
Zhenzhong (Jack) Xing's photo and bio (his own words) from him, 2026-12-14.
Keyi's photo and text from John, 2026-12-14 (the photo cropped square at his head and shoulders).
Bingran You's bio from John (lightly edited), his photo from his homepage (bingran.ai), cropped to head and shoulders, 2026-12-14.
Yuewen Hou's photo from John, cropped square at his head and shoulders, 2026-12-14.
Zhuangzhuang Chen's photo and bio from John, 2026-12-15 (the photo cropped square at his head and shoulders).
"""

from __future__ import annotations

GROUPS = (
    ("team", "PhD Students and Postdocs", "The people who build the compiler, the verifier, the studio and this website."),
    ("faculty", "Leading Faculty", "The faculty who lead the collaboration."),
    ("collaborators", "Collaborators and advisors", "The physicists and computer scientists the design questions are worked out with."),
    ("alumni", "Alumni", "Earlier contributors."),
)

PEOPLE: list[dict] = [
    {
        "name": "Jens Palsberg",
        "role": "Professor of Computer Science",
        "affiliation": "University of California, Los Angeles",
        "group": "faculty",
        "about": "Professor and former chair of Computer Science at UCLA, working on programming "
                 "languages, software engineering and quantum computing.",
        "links": {"Homepage": "https://web.cs.ucla.edu/~palsberg/"},
        "photo": "jens-palsberg.jpg",
    },
    {
        "name": "Hartmut Häffner",
        "role": "Professor of Physics",
        "affiliation": "University of California, Berkeley",
        "group": "faculty",
        "about": "Leads the trapped-ion group at UC Berkeley, whose recent work includes "
                 "ultra-low-noise and 3D-printed ion traps, control of a quantum rotor and "
                 "trapped electrons.",
        "links": {"Group": "https://ions.berkeley.edu/"},
        "photo": "hartmut-haffner.jpg",
    },
    {
        "name": "John Zhuoyang Ye",
        "role": "Lead developer",
        "affiliation": "University of California, Los Angeles",
        "group": "team",
        "about": "Builds the compiler, the Lean-checked verifier, the studio and this website, "
                 "and runs the architecture studies behind the leaderboard.",
        "links": {"GitHub": "https://github.com/yezhuoyang"},
        "photo": "john-zhuoyang-ye.jpg",
    },
    {
        "name": "Ke Sun",
        "role": "Team Lead",
        "affiliation": "University of California, Berkeley",
        "group": "team",
        "about": "I originated the project idea within the NQVL FTL project to design a compiler "
                 "mapping user-level quantum circuits down to QCCD ion-trap hardware. Working "
                 "alongside students across QEC, compilation, and hardware engineering, we "
                 "developed a collaborative web platform where I focused on defining ion movement "
                 "and gate primitives, analyzing fabrication constraints, and exploring 3D "
                 "shuttling concepts.",
        "links": {},
        "photo": "ke-sun.jpg",
    },
    {
        "name": "Zhuangzhuang Chen",
        "role": "Team member",
        "affiliation": "University of Arizona",
        "group": "team",
        "about": "Zhuangzhuang Chen is a PhD candidate at the University of Arizona, specializing in quantum "
                 "error correction and fault-tolerant quantum computing. His research focuses on logical "
                 "circuit synthesis for stabilizer codes, fault-tolerant logical operations, and "
                 "circuit-level error correction. He is particularly interested in bridging mathematical "
                 "foundations, quantum algorithms, and practical hardware constraints to enable scalable "
                 "fault-tolerant quantum computing.",
        "links": {},
        "photo": "zhuangzhuang-chen.jpg",
    },
    {
        "name": "Jaewon",
        "role": "Team member",
        "affiliation": "University of California, Berkeley",
        "group": "team",
        "about": "Reran our schedules for the Jones et al. layouts and found that they did not keep "
                 "each qubit's gate order, which is why the compiler now never reorders an input "
                 "circuit; checks the reproduced numbers against the papers.",
        "links": {},
    },
    {
        "name": "Alex",
        "role": "Team member",
        "affiliation": "University of Michigan",
        "group": "team",
        "about": "Alexander Knapen is a third-year PhD student at the University of Michigan. His research "
                 "focuses on hardware accelerators for quantum error correction decoding and classical "
                 "resource modeling for fault-tolerant quantum computing.",
        "links": {"Homepage": "https://aknapen.github.io/"},
        "photo": "alexander-knapen.jpg",
    },
    {
        "name": "Yuewen",
        "role": "Team member",
        "affiliation": "University of Michigan",
        "group": "team",
        "about": "Yuewen Hou is a third-year Ph.D. student at the University of Michigan. His research "
                 "focuses on quantum error correction, classical simulation of quantum programs, "
                 "and quantum algorithms.",
        "links": {},
        "photo": "yuewen-hou.jpg",
    },
    {
        "name": "Jack",
        "role": "Team member",
        "affiliation": "Cornell University",
        "group": "team",
        "about": "Zhenzhong (Jack) Xing is a Ph.D. candidate at Cornell University. His research focuses "
                 "on the design and optimization of trapped-ion quantum computing systems.",
        "links": {},
        "photo": "zhenzhong-jack-xing.jpg",
    },
    {
        "name": "Keyi (殷柯轶)",
        "role": "Team member",
        "affiliation": "University of California, San Diego",
        "group": "team",
        "about": "Suggested improvements to the compiler and proposed QEC codes to add to the benchmark "
                 "suite. Runs the distributed sampling behind Goal 3: more than 15,000 accepted shards "
                 "over four billion shots, under both the MS and RZZ gate sets.",
        "links": {},
        "photo": "keyi.jpg",
    },
    {
        "name": "Bingran You",
        "role": "Team member",
        "affiliation": "University of California, Berkeley",
        "group": "team",
        "about": "Bingran You builds reliable AI systems and runs trapped-ion experiments in atomic, "
                 "molecular and optical physics.",
        "links": {"Homepage": "https://bingran.ai/"},
        "photo": "bingran-you.jpg",
    },
]

#: Who leads, who funds, and where the contributors are based -- in that order on the page.
#: `logo` and `url` are both optional: an entry without a logo is a text card, and one without
#: a url is not a link.  The contributor institutions are here because someone from each was
#: invited to the project, read off their invitation's email domain; being listed says a
#: contributor is based there, not that the institution is a partner.
#:
#: Every mark is the institution's own public-domain wordmark from Wikimedia Commons -- the
#: same source and licence as the original UCLA and Berkeley marks -- and deliberately not a
#: seal or an athletics logo: `University_of_Arizona_logo.svg`,
#: `University_of_Michigan_wordmark.svg`, `University_of_California,_San_Diego_logo.svg`,
#: `Cornell_University_logo.svg`, each licence read on its Commons page before use.
INSTITUTIONS = (
    # first: the project QCCD studio grew out of (Hartmut Haeffner, 2026-10-21: "it was triggered
    # mostly by FTL, so maybe we should put this a bit more front and center")
    {"name": "FTL: Accelerating Fault-Tolerant Quantum Logic", "short": "NQVL FTL",
     "url": "https://www.samueli.ucla.edu/ucla-led-team-selected-for-national-science-foundation-quantum-technology-award/",
     "what": "The project QCCD studio grew out of, and its funder: the UCLA-led project of the NSF National "
             "Quantum Virtual Laboratory that is designing a fault-tolerant trapped-ion (QCCD) computer "
             "with 60 logical qubits."},
    {"name": "University of California, Los Angeles", "short": "UCLA", "url": "https://www.ucla.edu/",
     "logo": "ucla.svg", "what": "Leads the project."},
    {"name": "University of California, Berkeley", "short": "UC Berkeley", "url": "https://www.berkeley.edu/",
     "logo": "berkeley.svg", "what": "Partner in the collaboration."},
    {"name": "Challenge Institute for Quantum Computation", "short": "CIQC", "url": "https://ciqc.berkeley.edu/",
     "logo": "ciqc.png", "what": "Funds the work, as an NSF Quantum Leap Challenge Institute."},
    {"name": "University of Arizona", "short": "Arizona", "url": "https://www.arizona.edu/",
     "logo": "arizona.svg", "what": "A contributor is based here."},
    {"name": "University of Michigan", "short": "Michigan", "url": "https://umich.edu/",
     "logo": "michigan.svg", "what": "Contributors are based here."},
    {"name": "University of California, San Diego", "short": "UC San Diego", "url": "https://ucsd.edu/",
     "logo": "ucsd.svg", "what": "A contributor is based here."},
    {"name": "Cornell University", "short": "Cornell", "url": "https://www.cornell.edu/",
     "logo": "cornell.svg", "what": "A contributor is based here."},
)

#: How to be listed: the sentence on the page, so the process is written down once.
JOIN = ("To be listed here, add yourself in a pull request, or open a thread on the Discuss "
        "page. Contributors to the code are also on GitHub's contributor graph.")
