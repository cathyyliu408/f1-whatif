"""Smoke test: the project's packages can be imported.
Add each new module here as we create it."""


def test_packages_import():
    import f1whatif
    import f1whatif.analyses
    import f1whatif.analyses.montecarlo
    import f1whatif.analyses.rescore
    import f1whatif.analyses.robustness
    import f1whatif.acquire
    import f1whatif.clean
    import f1whatif.db
    import f1whatif.rules
    import f1whatif.saved
    import f1whatif.scoring
    import f1whatif.validation
    import api.main
    import api
