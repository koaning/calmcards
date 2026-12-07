"""Routes for the Markdown-backed documentation section.

The docs are public on purpose: they hold no user data, and people (and LLMs)
should be able to read them, including the raw `.md` twins, without logging in.
"""
from flask import Blueprint, abort, redirect, render_template, url_for

from src.content.markdown_docs import markdown_response
from src.content.resources import SECTIONS, get_topic, load_raw, render_html

docs_bp = Blueprint('docs', __name__)


@docs_bp.route('/docs', strict_slashes=False)
def hub():
    return render_template('resources/hub.html', sections=SECTIONS, active_slug=None)


@docs_bp.route('/docs.md')
def hub_md():
    return markdown_response(load_raw(''))


@docs_bp.route('/docs/<slug>')
def topic(slug):
    if slug.endswith('.md'):
        raw = load_raw(slug[:-3])
        if raw is None:
            abort(404)
        return markdown_response(raw)

    topic_obj = get_topic(slug)
    if topic_obj is None:
        abort(404)
    return render_template(
        'resources/page.html',
        sections=SECTIONS,
        active_slug=slug,
        topic=topic_obj,
        body_html=render_html(slug),
    )


# Preserve existing external links while making /docs the one canonical home.
@docs_bp.route('/resources', strict_slashes=False)
def legacy_hub():
    return redirect(url_for('docs.hub'), code=308)


@docs_bp.route('/resources.md')
def legacy_hub_md():
    return redirect(url_for('docs.hub_md'), code=308)


@docs_bp.route('/resources/<slug>')
def legacy_topic(slug):
    return redirect(url_for('docs.topic', slug=slug), code=308)
