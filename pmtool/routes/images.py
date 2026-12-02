"""``/api/images``: images on Needs-you answers (:mod:`pmtool.images`;
docs/spikes/needs-you-images.md, sections 4 and 5.1). The board uploads a
pasted, dropped or chosen file as the raw body of a POST (a draft of one
Needs-you item), lists an item's drafts, shows an image and removes a
draft. Images are served only here, under ``/api/``, so the network
listener's login gate and the page token cover them like every other
read and write."""

from pmtool import db, images, static_cache
from pmtool.routes import HTTPError, Raw, route

# Sent with every image (section 4): the checked type only, no sniffing,
# no script even if a browser rendered the bytes as a document, no other
# site's page embedding it, and a revalidation on every use so a device
# that was logged out gets 401, not a cached copy.
CSP = ("default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; "
       "sandbox; frame-ancestors 'none'")


def _refused(e):
    return HTTPError(e.status, str(e))


def _no_image(image_id, project):
    return HTTPError(404, "no image %s in project %s"
                     % (str(image_id)[:64], project))


def _project(req, image_id=None):
    p = req.params["project"]
    if not p or db.get_project(req.conn, p) is None:
        if image_id is not None:
            raise _no_image(image_id, p)
        raise HTTPError(404, "unknown project %r" % p)
    return p


@route("POST", "images/<project>", query="key=", raw_body=True,
       max_body=images.MAX_BYTES, too_large=images.too_large_upload,
       doc="""the image's bytes as the body (Content-Type:
       application/octet-stream, at most 8 MB): a draft for Needs-you item
       KEY (task:SLUG, squad:NAME, request:ID). 201 {image: {id, url,
       type, width, height, bytes, missing, state, key}}; 400 not a PNG,
       JPEG, WebP or GIF, damaged, too many pixels, empty, a setup: key,
       the same image twice; 404 nothing waits on you as KEY; 409 six
       already, or the project's 512 MB; 413 over 8 MB""")
def post_image(req):
    p = _project(req)
    try:
        row = images.add_draft(req.conn, p, req.query.get("key", ""),
                               req.raw, author="you")
    except images.Refused as e:
        raise _refused(e) from None
    try:
        images.sweep(req.conn)
    except Exception:  # noqa: BLE001 - the upload is stored
        pass
    return 201, {"image": images.board_shape(row)}, None


@route("GET", "images/<project>", query="key=",
       doc="""{images: [image]}: the drafts made for Needs-you item KEY,
       in their order""")
def get_drafts(req):
    p = _project(req)
    return {"images": [images.board_shape(r) for r in
                       images.drafts(req.conn, p, req.query.get("key", ""))]}


@route("GET", "images/<project>/<id>",
       doc="""the image's bytes, with its checked Content-Type, nosniff, a
       sandboxing CSP, Cross-Origin-Resource-Policy same-origin and
       Cache-Control private, no-cache with an ETag (304 when
       If-None-Match matches); 404 unknown or no longer on this
       computer""")
def get_image(req):
    image_id = req.params["id"]
    if not images.check_id(image_id):
        raise _no_image(image_id, req.params["project"])
    p = _project(req, image_id)
    row = images.get(req.conn, p, image_id)
    if row is None:
        raise _no_image(image_id, p)
    data = images.read_file(row)
    if data is None:
        raise HTTPError(404, images.GONE)
    ctype = images.CONTENT_TYPE[row["type"]]
    tag = '"%s"' % row["sha256"]
    headers = {
        "Content-Disposition": 'inline; filename="image-%s.%s"'
                               % (row["id"][:8], images.EXT[row["type"]]),
        "Content-Security-Policy": CSP,
        "Cross-Origin-Resource-Policy": "same-origin",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "private, no-cache",
        "ETag": tag,
    }
    if static_cache.matches(req.headers.get("If-None-Match"), tag):
        headers["Content-Length"] = str(len(data))
        return Raw(b"", ctype, headers, status=304)
    return Raw(data, ctype, headers)


@route("DELETE", "images/<project>/<id>",
       doc="""remove a draft (its row and its file): {deleted: ID}; 409
       for an image sent with an answer""")
def delete_image(req):
    p = _project(req)
    try:
        return {"deleted": images.remove_draft(req.conn, p,
                                               req.params["id"])}
    except images.Refused as e:
        raise _refused(e) from None
