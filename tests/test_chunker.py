import textwrap
from workers.chunker import chunk_diff

def test_empty_diff():
    # Test 1 — empty diff
    result = chunk_diff("")
    assert result == [], "Empty diff should return empty list"
    print("✅ Test 1 passed — empty diff")

def test_single_file_diff():
    # Test 2 — single file diff
    single = """diff --git a/auth.py b/auth.py
    index 1234567..abcdefg 100644
    --- a/auth.py
    +++ b/auth.py
    @@ -1,3 +1,4 @@
    def login(user, password):
    -    return True
    +    if not user or not password:
    +        raise ValueError("Missing credentials")
    +    return True"""

    result = chunk_diff(single)
    assert len(result) == 1, "Single file should produce one chunk"
    assert result[0].filename == "auth.py"
    print("✅ Test 2 passed — single file")

def test_multi_file():
    diff = textwrap.dedent("""\
        diff --git a/auth.py b/auth.py
        index 1234567..abcdefg 100644
        --- a/auth.py
        +++ b/auth.py
        @@ -1,3 +1,3 @@
        -def login(): pass
        +def login(user, password): pass
        diff --git a/utils.py b/utils.py
        index abcdefg..1234567 100644
        --- a/utils.py
        +++ b/utils.py
        @@ -1,2 +1,2 @@
        -def helper(): pass
        +def helper(x): return x""")

    result = chunk_diff(diff)
    assert len(result) == 2
    assert result[0].filename == "auth.py"
    assert result[1].filename == "utils.py"