def test_package_and_disclaimer():
    import efc

    assert efc.__version__ == "0.1.0"
    assert efc.DISCLAIMER == "Educational project. Personal paper portfolio. Not investment advice."
