"""What an agent may do on a page: `web/pageact.js` implements each, and nothing else runs.

On its own, so that what only lists the actions (the website's page on agents, the interface
document) does not load the web service and its packages."""

PAGE_ACTIONS = ("read", "scroll", "highlight", "click", "fill", "press", "navigate", "step", "open_lesson",
                "studio", "debug", "wait", "comments", "comment", "reply", "resolve")
