"""Smoke test: the project's packages can be imported.
Add each new module here as we create it."""


def test_packages_import():
    import f1whatif
    import f1whatif.analyses
    import f1whatif.acquire
    import api
