"""The image routes (pmtool/routes/images.py; docs/spikes/needs-you-images.md,
sections 4 and 5.1): upload as a raw body with the page token, list a
key's drafts, serve with the designed headers (304 on a matching ETag),
remove a draft; the network listener's login gate in front of all of
them. And the route framework's raw body and raw response, on their own
(tests/test_routes.py tests the rest of it)."""

import http.client
import json
import os
import socket
import time
from unittest import mock

from pmtool import db, images, lan_gate, routes, server
from tests import image_fixtures as fx
from tests.test_lan import LanCase
from tests.test_server import ServerTestCase

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; "
                               "style-src 'unsafe-inline'; sandbox; "
                               "frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "private, no-cache",
}
OCTET = {"Content-Type": "application/octet-stream"}


class ImagesServerCase(ServerTestCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"PM_HOME": self._tmp.name})
        p.start()
        self.addCleanup(p.stop)
        conn = db.connect()
        db.update_task(conn, "alpha", "api", owner="you", status="review")
        db.update_task(conn, "beta", "docs", owner="you")
        conn.close()

    def upload(self, data, key="task:api", project="alpha", status=201,
               headers=None):
        resp, body = self.request(
            "POST", "/api/images/%s?key=%s" % (project, key), body=data,
            headers=dict(OCTET, **(headers or {})))
        self.assertEqual(resp.status, status, body)
        self.assertTrue(resp.getheader("Content-Type").startswith(
            "application/json"))
        return json.loads(body)

    def refusal(self, data, status, **kw):
        out = self.upload(data, status=status, **kw)
        self.assertEqual(set(out), {"error"})
        return out["error"]

    def all_headers(self, resp):
        return {k: resp.headers.get_all(k) for k in resp.headers.keys()}


class Upload(ImagesServerCase):
    def test_upload_answers_the_board_shape(self):
        data = fx.png(4, 3)
        img = self.upload(data)["image"]
        self.assertRegex(img["id"], r"^[0-9a-f]{32}$")
        self.assertEqual(img, {"id": img["id"], "url": "/api/images/alpha/"
                               + img["id"], "type": "png", "width": 4,
                               "height": 3, "bytes": len(data),
                               "missing": False, "state": "draft",
                               "key": "task:api"})
        path = os.path.join(self._tmp.name, "images", img["id"] + ".png")
        with open(path, "rb") as f:
            self.assertEqual(f.read(), data)
        listed = self.get("/api/images/alpha?key=task:api")["images"]
        self.assertEqual(listed, [img])
        self.assertEqual(self.get("/api/images/alpha?key=task:ui"),
                         {"images": []})

    def test_refusals_with_their_words(self):
        self.assertEqual(self.refusal(fx.HTML, 400),
                         "This file isn't a PNG, JPEG, WebP or GIF image (pm "
                         "looks at what is in the file, not its name), so it "
                         "wasn't added.")
        self.assertEqual(self.refusal(fx.SVG_BOM, 400),
                         "This file is an SVG image, and SVG isn't accepted "
                         "because it can carry scripts. Export it as PNG and "
                         "add that.")
        self.assertEqual(self.refusal(fx.png(1, 1)[:20], 400),
                         "This file looks like a PNG image but is cut short "
                         "or damaged, so it wasn't added.")
        self.assertEqual(self.refusal(fx.png_header(20000, 900), 400),
                         "This file is 20000 x 900 pixels; an image can be "
                         "at most 16384 pixels on a side and 40 megapixels.")
        self.assertEqual(self.refusal(b"", 400), "This file is empty.")
        self.assertEqual(self.refusal(fx.png(), 400, key="setup:web"),
                         "Nothing to attach to: this item is done in a "
                         "terminal, not answered.")
        self.assertEqual(self.refusal(fx.png(), 404, key="task:ui"),
                         "nothing waits on you as task:ui in alpha")
        self.assertEqual(self.refusal(fx.png(), 404, key="task:docs"),
                         "nothing waits on you as task:docs in alpha")
        self.assertIn("unknown project", self.refusal(fx.png(), 404,
                                                      project="nope"))
        for i in range(6):
            self.upload(fx.png(i + 1, 1))
        self.assertEqual(self.refusal(fx.png(1, 1), 409),
                         "An answer can carry at most 6 images: remove one "
                         "to add another.")
        other = self.upload(fx.gif(), key="task:docs", project="beta")
        self.assertEqual(other["image"]["key"], "task:docs")
        self.assertEqual(self.refusal(fx.gif(), 400, key="task:docs",
                                      project="beta"),
                         "This image is already in your answer.")
        with mock.patch.object(images, "PROJECT_MAX_BYTES", 100):
            self.assertTrue(self.refusal(fx.png(7, 7), 409, key="task:docs",
                                         project="beta").startswith(
                "Project beta already holds 0.0 KB of images; adding this "
                "one would pass 512 MB."))
        # Nothing refused was stored.
        self.assertEqual(len(os.listdir(os.path.join(self._tmp.name,
                                                     "images"))), 7)

    def test_over_8_mb_is_refused_before_it_is_read(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.putrequest("POST", "/api/images/alpha?key=task:api",
                        skip_host=True, skip_accept_encoding=True)
        for k, v in {"Host": self.host, "Content-Type":
                     "application/octet-stream",
                     "Content-Length": str(images.MAX_BYTES + 1),
                     server.TOKEN_HEADER: self.srv.write_token}.items():
            conn.putheader(k, v)
        conn.endheaders()
        conn.send(fx.png())  # a few bytes of the 8 MB it announced
        resp = conn.getresponse()
        self.assertEqual(resp.status, 413)
        self.assertEqual(json.loads(resp.read()), {"error": (
            "This file is 8.0 MB; an image can be at most 8 MB. Crop it or "
            "save it as JPEG, then add it again.")})
        self.assertFalse(os.path.exists(os.path.join(self._tmp.name,
                                                     "images")))
        # Exactly 8 MB is accepted.
        img = self.upload(fx.png_header(10, 10, pad_to=images.MAX_BYTES))
        self.assertEqual(img["image"]["bytes"], images.MAX_BYTES)

    def test_writes_need_the_token_the_origin_and_octet_stream(self):
        resp, data = self.request(
            "POST", "/api/images/alpha?key=task:api", body=fx.png(),
            headers=dict(OCTET, **{server.TOKEN_HEADER: None}))
        self.assertEqual(resp.status, 403)
        self.assertEqual(resp.getheader(server.TOKEN_REFUSED_HEADER),
                         "missing")
        self.assertEqual(json.loads(data)["error"], server.TOKEN_REFUSED)
        resp, _ = self.request(
            "POST", "/api/images/alpha?key=task:api", body=fx.png(),
            headers=dict(OCTET, **{server.TOKEN_HEADER: "wrong"}))
        self.assertEqual(resp.status, 403)
        resp, _ = self.request(
            "POST", "/api/images/alpha?key=task:api", body=fx.png(),
            headers=dict(OCTET, Origin="http://evil.example"))
        self.assertEqual(resp.status, 403)
        for ctype in ("application/json", "image/png", "text/plain", None):
            with self.subTest(ctype=ctype):
                resp, data = self.request(
                    "POST", "/api/images/alpha?key=task:api",
                    body=fx.png(), headers={"Content-Type": ctype})
                self.assertEqual(resp.status, 415)
                self.assertEqual(json.loads(data)["error"], "Content-Type "
                                 "must be application/octet-stream")
        self.assertFalse(os.path.exists(os.path.join(self._tmp.name,
                                                     "images")))

    def test_upload_sweeps(self):
        folder = os.path.join(self._tmp.name, "images")
        self.upload(fx.png(1, 1))
        orphan = os.path.join(folder, "ab" * 16 + ".png")
        with open(orphan, "wb") as f:
            f.write(b"x")
        t = time.time() - 3600
        os.utime(orphan, (t, t))
        self.upload(fx.png(2, 2))
        self.assertFalse(os.path.exists(orphan))
        # pm serve sweeps as it starts (server.sweep_images), and a
        # failure there never stops the board.
        with open(orphan, "wb") as f:
            f.write(b"x")
        os.utime(orphan, (t, t))
        server.sweep_images(self.srv)
        self.assertFalse(os.path.exists(orphan))
        with mock.patch.object(images, "sweep", side_effect=OSError("x")), \
                self.assertLogs("pmtool.server", "WARNING"):
            server.sweep_images(self.srv)


class Serve(ImagesServerCase):
    def setUp(self):
        super().setUp()
        self.data = fx.png(6, 5)
        self.img = self.upload(self.data)["image"]
        self.url = self.img["url"]

    def test_headers_exactly(self):
        conn = db.connect()
        sha = images.get(conn, "alpha", self.img["id"])["sha256"]
        conn.close()
        resp, body = self.request("GET", self.url)
        self.assertEqual(resp.status, 200)
        self.assertEqual(body, self.data)
        h = self.all_headers(resp)
        want = dict(HEADERS, **{
            "Content-Type": "image/png",
            "Content-Length": str(len(self.data)),
            "Content-Disposition": 'inline; filename="image-%s.png"'
                                   % self.img["id"][:8],
            "ETag": '"%s"' % sha})
        for k, v in want.items():
            self.assertEqual(h.get(k), [v], k)  # once, with this value
        self.assertIsNone(resp.getheader("Access-Control-Allow-Origin"))
        self.assertIsNone(resp.getheader("Set-Cookie"))
        # HEAD: the same headers, no body.
        resp, body = self.request("HEAD", self.url)
        self.assertEqual((resp.status, body), (200, b""))
        self.assertEqual(resp.getheader("ETag"), '"%s"' % sha)
        # Each type with its own Content-Type.
        for data, ctype in ((fx.gif(), "image/gif"),
                            (fx.WEBP_1X1, "image/webp"),
                            (fx.jpeg(10, 10), "image/jpeg")):
            img = self.upload(data)["image"]
            resp, body = self.request("GET", img["url"])
            self.assertEqual((resp.getheader("Content-Type"), body),
                             (ctype, data))

    def test_304_on_a_matching_etag(self):
        resp, _ = self.request("GET", self.url)
        tag = resp.getheader("ETag")
        for inm in (tag, "W/" + tag, '"nope", ' + tag, "*"):
            with self.subTest(inm=inm):
                resp, body = self.request("GET", self.url,
                                          headers={"If-None-Match": inm})
                self.assertEqual((resp.status, body), (304, b""))
                self.assertEqual(resp.getheader("ETag"), tag)
                self.assertEqual(resp.getheader("Cache-Control"),
                                 "private, no-cache")
        resp, body = self.request("GET", self.url,
                                  headers={"If-None-Match": '"other"'})
        self.assertEqual((resp.status, body), (200, self.data))

    def test_not_found(self):
        iid = self.img["id"]
        self.assertEqual(self.error("GET", "/api/images/beta/" + iid, 404),
                         "no image %s in project beta" % iid)
        self.assertEqual(self.error("GET", "/api/images/nope/" + iid, 404),
                         "no image %s in project nope" % iid)
        self.assertEqual(self.error("GET", "/api/images/alpha/" + "0" * 32,
                                    404),
                         "no image %s in project alpha" % ("0" * 32))
        for bad in ("..%2F..%2Fpm.db", "..%2fimages%2f" + iid + ".png",
                    iid.upper(), iid + ".png", iid[:-1]):
            with self.subTest(bad=bad):
                resp, data = self.request("GET", "/api/images/alpha/" + bad)
                self.assertEqual(resp.status, 404, data)
                self.assertTrue(json.loads(data)["error"].startswith(
                    "no image "))
        os.unlink(os.path.join(self._tmp.name, "images", iid + ".png"))
        self.assertEqual(self.error("GET", self.url, 404),
                         "this image is no longer on this computer")
        # A symlink in its place is not followed.
        target = os.path.join(self._tmp.name, "pm.db")
        os.symlink(target, os.path.join(self._tmp.name, "images",
                                        iid + ".png"))
        self.assertEqual(self.error("GET", self.url, 404),
                         "this image is no longer on this computer")

    def test_delete(self):
        iid = self.img["id"]
        resp, _ = self.request("DELETE", self.url,
                               headers={server.TOKEN_HEADER: None})
        self.assertEqual(resp.status, 403)
        resp, data = self.request("DELETE", self.url)
        self.assertEqual((resp.status, json.loads(data)),
                         (200, {"deleted": iid}))
        self.assertFalse(os.path.exists(os.path.join(
            self._tmp.name, "images", iid + ".png")))
        self.assertEqual(self.error("GET", self.url, 404),
                         "no image %s in project alpha" % iid)
        self.assertEqual(self.error("DELETE", self.url, 404),
                         "no image %s in project alpha" % iid)
        # An attached image stays.
        img = self.upload(fx.gif())["image"]
        conn = db.connect()
        images.attach_drafts(conn, "alpha", "task:api", [img["id"]],
                             "task_answer", event_id=1)
        conn.close()
        self.assertEqual(self.error("DELETE", img["url"], 409),
                         "This image was sent with an answer and stays "
                         "with it.")
        resp, _ = self.request("GET", img["url"])
        self.assertEqual(resp.status, 200)


class ImagesOnTheNetwork(LanCase):
    """The network listener: 401 before routing without a session; a
    logged-in device reads with its cookie and writes with the page
    token, as for every route."""

    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.update_task(conn, "zebraproject", "aardvark", owner="you")
        self.row = images.add_draft(conn, "zebraproject", "task:aardvark",
                                    fx.png(2, 2))
        conn.close()
        self.url = "/api/images/zebraproject/" + self.row["id"]

    def test_no_session_gets_401_for_every_image_route(self):
        for method, path, body in (
                ("GET", self.url, None), ("HEAD", self.url, None),
                ("GET", "/api/images/zebraproject?key=task:aardvark", None),
                ("POST", "/api/images/zebraproject?key=task:aardvark",
                 fx.png(3, 3)),
                ("DELETE", self.url, None)):
            with self.subTest(method=method, path=path):
                resp, data = self.request(method, path, body=body,
                                          headers=OCTET if body else None)
                self.assertEqual(resp.status, 401)
                self.assertNotIn(b"\x89PNG", data)
                if method != "HEAD":
                    self.assertEqual(json.loads(data),
                                     {"error": lan_gate.NEED_LOGIN})
        self.assertTrue(os.path.exists(images.path_of(self.row)))

    def test_a_logged_in_device(self):
        c = self.cookie()
        resp, data = self.request("GET", self.url, cookie=c)
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.getheader("Content-Type"), "image/png")
        self.assertEqual(resp.getheader("Cross-Origin-Resource-Policy"),
                         "same-origin")
        tok = self.page_token(c)
        hdrs = dict(OCTET, Origin="http://" + self.host)
        resp, data = self.request(
            "POST", "/api/images/zebraproject?key=task:aardvark",
            fx.png(3, 3), headers=hdrs, cookie=c)
        self.assertEqual(resp.status, 403)  # no token
        resp, data = self.request(
            "POST", "/api/images/zebraproject?key=task:aardvark",
            fx.png(3, 3), headers=dict(hdrs, **{server.TOKEN_HEADER: tok}),
            cookie=c)
        self.assertEqual(resp.status, 201, data)


# ---------------------------------------------------------------- framework

class RawBodyAndResponse(ServerTestCase):
    """routes.route(raw_body=True, max_body=N, too_large=fn), req.raw,
    req.headers and routes.Raw, on test routes; JSON routes unchanged."""

    def setUp(self):
        super().setUp()
        self.seen = []

        def put_raw(req):
            self.seen.append((req.raw, req.body, req.headers.get("X-Probe")))
            return routes.Raw(b"<b>" + req.raw, "text/plain; charset=utf-8",
                              {"Cache-Control": "private, no-cache",
                               "Content-Security-Policy": "sandbox",
                               "X-Extra": "1"}, status=202)

        def post_json(req):
            return {"n": len(json.dumps(req.body)), "raw": req.raw}

        for r in (routes.Route("PUT", "zz-raw/<x>", "", "test only", put_raw,
                               raw_body=True, max_body=10,
                               too_large=lambda n: "%d is too many" % n),
                  routes.Route("POST", "zz-json", "", "test only",
                               post_json)):
            routes.table().append(r)
            self.addCleanup(routes.table().remove, r)

    def test_raw_body_and_raw_response(self):
        resp, data = self.request("PUT", "/api/zz-raw/a", body=b"\x00\xffhi",
                                  headers=dict(OCTET, **{"X-Probe": "p"}))
        self.assertEqual((resp.status, data), (202, b"<b>\x00\xffhi"))
        self.assertEqual(self.seen, [(b"\x00\xffhi", None, "p")])
        h = {k: resp.headers.get_all(k) for k in resp.headers.keys()}
        # The route's headers replace the defaults of the same name, once.
        self.assertEqual(h["Content-Type"], ["text/plain; charset=utf-8"])
        self.assertEqual(h["Cache-Control"], ["private, no-cache"])
        self.assertEqual(h["Content-Security-Policy"], ["sandbox"])
        self.assertEqual(h["X-Extra"], ["1"])
        self.assertEqual(h["X-Content-Type-Options"], ["nosniff"])
        self.assertEqual(h["Content-Length"], [str(len(data))])
        # Exactly max_body is read; empty too.
        resp, _ = self.request("PUT", "/api/zz-raw/a", body=b"x" * 10,
                               headers=OCTET)
        self.assertEqual(resp.status, 202)
        resp, _ = self.request("PUT", "/api/zz-raw/a", body=b"",
                               headers=OCTET)
        self.assertEqual(resp.status, 202)
        self.assertEqual(self.seen[-1][0], b"")

    def test_raw_refusals(self):
        self.assertEqual(self.error("PUT", "/api/zz-raw/a", 413,
                                    body=b"x" * 11, headers=OCTET),
                         "11 is too many")
        self.assertEqual(self.error("PUT", "/api/zz-raw/a", 415,
                                    body=b'{"a": 1}'),
                         "Content-Type must be application/octet-stream")
        self.assertEqual(self.error("PUT", "/api/zz-raw/a", 403,
                                    body=b"x", headers=dict(
                                        OCTET, **{server.TOKEN_HEADER: None})),
                         server.TOKEN_REFUSED)
        self.assertEqual(self.error("PUT", "/api/zz-raw/a", 403, body=b"x",
                                    headers=dict(OCTET, Origin="http://x.y")),
                         "cross-origin request refused (Origin 'http://x.y')")
        self.assertEqual(self.seen, [])
        # Chunked and missing Content-Length.
        for extra, status in (({"Transfer-Encoding": "chunked"}, 400),
                              ({}, 411)):
            with self.subTest(status=status):
                s = socket.create_connection(("127.0.0.1", self.port), 5)
                self.addCleanup(s.close)
                head = "PUT /api/zz-raw/a HTTP/1.1\r\nHost: %s\r\n" \
                       "Content-Type: application/octet-stream\r\n" \
                       "%s: %s\r\n" % (self.host, server.TOKEN_HEADER,
                                       self.srv.write_token)
                for k, v in extra.items():
                    head += "%s: %s\r\n" % (k, v)
                s.sendall((head + "\r\n").encode())
                with http.client.HTTPResponse(s) as reply:
                    reply.begin()
                    self.assertEqual(reply.status, status, reply.read())
        # A body that ends before its Content-Length.
        s = socket.create_connection(("127.0.0.1", self.port), 5)
        self.addCleanup(s.close)
        s.sendall(("PUT /api/zz-raw/a HTTP/1.1\r\nHost: %s\r\nContent-Type: "
                   "application/octet-stream\r\nContent-Length: 8\r\n%s: %s"
                   "\r\n\r\nabc" % (self.host, server.TOKEN_HEADER,
                                    self.srv.write_token)).encode())
        s.shutdown(socket.SHUT_WR)
        # The server writes headers and body separately. Read the complete
        # HTTP response even when the first TCP read only gets headers.
        with http.client.HTTPResponse(s) as reply:
            reply.begin()
            data = reply.read()
            self.assertEqual(reply.status, 400, data)
            self.assertEqual(json.loads(data),
                             {"error": "the request body ended early"})
        self.assertEqual(self.seen, [])

    def test_json_routes_keep_their_64_kib_cap(self):
        self.assertEqual(server.MAX_BODY, 65536)
        body = {"k": "x" * 100}
        out = self.post("/api/zz-json", body)
        self.assertEqual(out, {"n": len(json.dumps(body)), "raw": None})
        big = json.dumps({"k": "x" * 65536}).encode()
        self.assertEqual(self.error("POST", "/api/zz-json", 413, body=big),
                         "request body too large (max 65536 bytes)")
        self.assertEqual(self.error("POST", "/api/zz-json", 415, body=b"{}",
                                    headers=OCTET),
                         "Content-Type must be application/json")
        # A JSON route's answer keeps the default headers.
        resp, _ = self.request("POST", "/api/zz-json", body={})
        self.assertEqual(resp.getheader("Content-Security-Policy"),
                         "default-src 'self'; frame-ancestors 'none'")
        self.assertEqual(resp.getheader("Cache-Control"), "no-store")

    def test_route_declarations(self):
        r = routes.Route("PUT", "zz-x", "", "", lambda req: {},
                         raw_body=True, max_body=5)
        self.assertFalse(r.body)
        self.assertEqual(r.max_body, 5)
        with self.assertRaises(ValueError):
            routes.Route("PUT", "zz-x", "", "", lambda req: {},
                         raw_body=True)
        plain = routes.Route("POST", "zz-y", "", "", lambda req: {})
        self.assertEqual((plain.body, plain.raw_body, plain.max_body),
                         (True, False, None))
        up = routes.find("POST", "images/<project>")
        self.assertEqual((up.raw_body, up.max_body, up.body),
                         (True, images.MAX_BYTES, False))
        self.assertEqual(up.too_large(images.MAX_BYTES + 1),
                         images.too_large("This file", images.MAX_BYTES + 1))
