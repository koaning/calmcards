import re

from src.content.markdown import markdown_parser, terminal


def test_terminal_default_args():
    content = "Hello, World!"
    result = str(terminal(content))

    assert content in result
    assert "Terminal" in result or "terminal" in result
    # Check for dark theme background color
    assert "#2D2D2D" in result
    # Check for dark theme text color
    assert "#F9F9F9" in result

def test_terminal_light_theme():
    content = "Light theme test"
    result = str(terminal(content, theme="light"))

    assert content in result
    # Check for light theme background color
    assert "#F0F0F0" in result
    # Check for light theme text color
    assert "#2D2D2D" in result

def test_terminal_custom_title():
    content = "Custom title test"
    title = "My Custom Terminal"
    result = str(terminal(content, title=title))

    assert content in result
    assert title in result

def test_terminal_content():
    content = "<span>Some HTML content</span>"
    result = str(terminal(content))

    assert content in result
    assert 'class="terminal-content"' in result


# --- markdown_parser: behavior we must preserve (cards path, raw markdown input) ---

def test_markdown_parser_renders_terminal_tag_in_raw_markdown():
    """A bare <terminal> tag in raw markdown gets replaced by the rendered widget."""
    src = "Before.\n\n<terminal>ls -la</terminal>\n\nAfter."
    out = markdown_parser(src)
    assert 'terminal-content' in out
    assert 'ls -la' in out


def test_markdown_parser_preserves_terminal_tag_inside_markdown_fence():
    """A <terminal> tag inside a triple-backtick fence is example text, not a widget."""
    src = "Outside\n\n```\n<terminal>not real</terminal>\n```\n\nEnd."
    out = markdown_parser(src)
    assert '<terminal>not real</terminal>' in out
    assert 'terminal-content' not in out


def test_markdown_parser_passes_plain_text_through_unchanged():
    """Content with no registered widget tags is returned verbatim."""
    src = "Just plain prose, **bold**, and `inline code`."
    assert markdown_parser(src) == src


# --- markdown_parser: regressions the fix targets (docs path, HTML input post md.convert) ---

def test_markdown_parser_preserves_literal_backticks_in_html_pre_block():
    """When given already-rendered HTML, literal triple-backticks inside <pre><code>
    must be preserved — the old splitter mistook them for fence markers."""
    html = (
        '<p>Wrap a block:</p>\n'
        '<pre><code>```python\ndef hello():\n    pass\n```\n</code></pre>\n'
        '<p>After.</p>'
    )
    out = markdown_parser(html)
    assert '<pre><code></code></pre>' not in out
    pre = re.search(r'<pre[^>]*>.*?</pre>', out, flags=re.DOTALL)
    assert pre is not None
    assert '```python' in pre.group(0)
    assert 'def hello()' in pre.group(0)


def test_markdown_parser_handles_widget_and_literal_backticks_together():
    """A doc with both a rendered <terminal> widget and a <pre> showing literal
    backticks: widget renders, backticks stay inside the pre block."""
    html = (
        '<p>A <terminal>ls</terminal> widget.</p>\n'
        '<pre><code>```python\nprint("hi")\n```\n</code></pre>'
    )
    out = markdown_parser(html)
    assert 'terminal-content' in out
    assert '<pre><code></code></pre>' not in out
    assert '```python' in out


def test_markdown_parser_leaves_widget_tags_inside_html_pre_block_alone():
    """A <pre>-wrapped HTML code example referencing <terminal> must not be
    rendered as a real widget — it's documentation."""
    html = (
        '<p>Example:</p>\n'
        '<pre><code>&lt;terminal&gt;example&lt;/terminal&gt;</code></pre>'
    )
    out = markdown_parser(html)
    assert 'terminal-content' not in out
    assert '&lt;terminal&gt;example&lt;/terminal&gt;' in out
