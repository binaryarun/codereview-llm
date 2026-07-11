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

def test_moderate_multi_file_diff_stays_one_chunk_per_file():
    # Regression test: with the old max_tokens=300 default, a diff like this
    # (several files, ~600-900 estimated tokens each) fragmented into ~14
    # tiny sub-chunks. With the new max_tokens=5000 default, each file
    # should fit comfortably in a single chunk — no sub-splitting.
    files = ["auth.py", "utils.py", "models.py"]
    diff_parts = []
    for name in files:
        # ~700 estimated tokens per file body (estimate_tokens is len//4)
        body_line = "+    x = do_something_with(a, b, c)  # padding line to inflate size\n"
        body = body_line * 40
        diff_parts.append(
            f"diff --git a/{name} b/{name}\n"
            f"index 1234567..abcdefg 100644\n"
            f"--- a/{name}\n"
            f"+++ b/{name}\n"
            f"@@ -1,3 +1,{3 + 40} @@\n"
            f"{body}"
        )
    diff = "\n".join(diff_parts)

    result = chunk_diff(diff)
    assert len(result) == len(files), "Each file should be exactly one chunk, not split further"
    assert [c.filename for c in result] == files