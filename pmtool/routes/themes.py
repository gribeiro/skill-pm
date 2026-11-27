"""``/api/themes``: the board's themes (``pmtool.themes``), one per file in
``pmtool/static/themes/``. Read-only; the pick itself is the pref
``board.theme-name`` (docs/design/themes.md)."""

from pmtool import themes
from pmtool.routes import route


@route("GET", "themes", doc="""the themes the board can use
       (``themes.listing``): {default, attribute, themes: [{id, name,
       author, licence, credit, description, fonts, preview: {light:
       {token: hex}, dark: {...}}}]}, the default theme first; a theme
       file that breaks the contract is left out""")
def get_themes(req):
    return {"default": themes.DEFAULT_ID, "attribute": themes.ATTRIBUTE,
            "themes": themes.listing()}
