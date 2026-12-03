// PM local board: the images a question was asked with (`pm task ask`,
// `pm squad ask` or `pm request ask` with --image; pmtool/question_images.py,
// docs/spikes/needs-you-images.md, sections 5.4 and 5.5). Each Needs-you
// item carries `images` (the board's shape: {id, url, type, width, height,
// missing}). The open question shows them under its row's question and
// before its choices: a list named "Images with this question", each a
// thumbnail link that opens the full image in a new tab (the image route's
// CSP lets the browser's own viewer show it; no in-page viewer). A missing
// file is a box saying "Image missing". The row says how many there are
// ("2 images"). The list is part of the question's form, which the strip
// keeps across polls while the question is the same (needs.js), so a poll
// neither redraws nor refetches a thumbnail.
import { el, feature } from "/core.js";

export var LABEL = { png: "PNG", jpeg: "JPEG", webp: "WebP", gif: "GIF" };

// "the PM", "the lead of squad web", "the assistant": who asked, inside a sentence.
export function fromWho(item) {
  var a = (item && item.asker) || {};
  if (a.who === "lead") return a.squad ? "the lead of squad " + a.squad : "the lead";
  if (a.who === "assistant") return "the assistant";
  return "the PM";
}

// "Image 1 of 2 from the PM: PNG, 1440 by 900, opens full size in a new tab"
export function imageName(item, im, i, n) {
  var what = (LABEL[im.type] || String(im.type || "").toUpperCase()) + ", " + im.width + " by " + im.height;
  return "Image " + (i + 1) + " of " + n + " from " + fromWho(item) + ": " + what +
    (im.missing ? ", missing" : ", opens full size in a new tab");
}

function tile(item, im, i, n) {
  var li = el("li", "q-shot");
  li.dataset.id = im.id;
  if (im.missing) {
    var box = el("span", "q-shot-missing", "Image missing");
    box.setAttribute("role", "img");
    box.setAttribute("aria-label", imageName(item, im, i, n));
    li.append(box);
    return li;
  }
  var a = el("a", "q-shot-link");
  a.href = im.url;
  a.target = "_blank";
  a.rel = "noopener";
  a.title = "Open full size in a new tab";
  a.setAttribute("aria-label", imageName(item, im, i, n));
  var img = el("img", "q-shot-img");
  img.alt = "";
  img.width = im.width;
  img.height = im.height;
  img.loading = "lazy";
  img.decoding = "async";
  img.src = im.url;
  a.append(img);
  li.append(a);
  return li;
}

// The list for `item`'s question images, or null when it has none.
export function questionImages(item) {
  var list = (item && item.images) || [];
  if (!list.length) return null;
  var ul = el("ul", "q-shots");
  ul.setAttribute("aria-label", "Images with this question");
  list.forEach(function (im, i) { ul.append(tile(item, im, i, list.length)); });
  return ul;
}

// "2 images" for the closed row, or null.
export function questionImagesNote(item) {
  var n = ((item && item.images) || []).length;
  if (!n) return null;
  var s = el("span", "q-shots-note", n === 1 ? "1 image" : n + " images");
  s.title = "The question comes with " + (n === 1 ? "an image" : n + " images") + ": open it to see them";
  return s;
}

feature({ name: "question-images", order: 157,
          ui: { questionImages: questionImages, questionImagesNote: questionImagesNote } });
