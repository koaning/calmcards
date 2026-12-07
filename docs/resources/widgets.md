---
title: "Widgets: terminal & code"
blurb: Embed command-line snippets and syntax-highlighted code.
---

# Widgets: terminal & code

Two of the most common card embellishments: a styled terminal window for command-line snippets, and fenced code blocks with syntax highlighting.

## Terminal widget

Wrap commands in a `<terminal>` tag for a macOS-style window with traffic-light dots and a title bar.

```html card
<terminal title="My Terminal">
git init
git add .
</terminal>
```

The `title` attribute defaults to `terminal` if omitted.

## Code highlighting

Wrap a block in triple backticks with a language hint and you get syntax highlighting for free.

````markdown card
```python
def hello():
    print("Hello!")
    return 42
```
````

Supported languages include Python, JavaScript, HTML, CSS, Bash, JSON, and many more — anything in the [highlight.js common bundle](https://highlightjs.org/) will work.

Code blocks adapt to dark mode automatically: light theme uses GitHub, dark mode uses Atom One Dark.
