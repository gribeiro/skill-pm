// Fixed JavaScript for Automation. JSON goes in and out on pipes.
ObjC.import("Foundation");
ObjC.import("CoreServices");
ObjC.import("CoreGraphics");

const MAX_ROWS = 200;
const MAX_WIRE = 65536;
const APP_IDS = { apple_notes: "com.apple.Notes", apple_calendar: "com.apple.iCal" };

function permitted(bundle, foreground, uid) {
    try {
        const session = $.CGSessionCopyCurrentDictionary();
        if (!session || session.isNil()) return false;
        const user = session.objectForKey($.kCGSessionUserIDKey);
        if (ObjC.unwrap(user) !== uid) return false;
        const target = $.NSAppleEventDescriptor.descriptorWithBundleIdentifier(bundle);
        // Preflight in this osascript process so TCC uses its actual responsible app.
        return $.AEDeterminePermissionToAutomateTarget(
            target.aeDesc, 0x2a2a2a2a, 0x2a2a2a2a, foreground === true
        ) === 0;
    } catch (_) {
        return false;
    }
}

function byteLength(value) {
    return $(value).lengthOfBytesUsingEncoding($.NSUTF8StringEncoding);
}

function visit(collection, callback) {
    const count = collection.length;
    if (!Number.isSafeInteger(count) || count < 0) throw Error("Unsupported collection");
    for (let i = 0; i < Math.min(count, MAX_ROWS); i++) {
        if (!callback(collection.at(i))) return false;
    }
    return count <= MAX_ROWS;
}

function containerId(container, notes) {
    return notes ? container.id() : container.calendarIdentifier();
}

function scope(app, notes, id) {
    const container = (notes ? app.folders : app.calendars).byId(id);
    if (containerId(container, notes) !== id) throw Error("Scope unavailable");
    return container;
}

function noteMetadata(note) {
    if (note.passwordProtected() !== false) return null;
    return { locator: note.id(), title: note.name(), at: note.creationDate().toISOString() };
}

function metadata(item, notes) {
    if (notes) {
        try {
            return noteMetadata(item);
        } catch (error) {
            if (error.errorNumber === -1743) throw error;
            return null;
        }
    }
    const allDay = item.alldayEvent();
    const recurrence = item.recurrence();
    if (typeof allDay !== "boolean" ||
        (recurrence !== null && typeof recurrence !== "string")) {
        throw Error("Unsupported event");
    }
    if (allDay || recurrence) return null;
    return { locator: item.uid(), title: item.summary(), at: item.endDate().toISOString() };
}

function list(request, container, notes, start, end) {
    const dates = [{ _greaterThanEquals: start }, { _lessThan: end }];
    const dateField = notes ? "creationDate" : "endDate";
    const collection = notes ? container.notes : container.events;
    const bounded = collection.whose({
        _and: [{ [dateField]: dates[0] }, { [dateField]: dates[1] }]
    });
    const reply = { status: "ok", scope_id: request.scope_id, records: [], omitted: 0, complete: false };
    reply.complete = visit(bounded, item => {
        const row = metadata(item, notes);
        if (row === null) {
            reply.omitted++;
        } else {
            const at = new Date(row.at);
            if (!(start <= at && at < end)) throw Error("Unexpected date");
            reply.records.push(row);
            if (byteLength(JSON.stringify(reply)) >= MAX_WIRE - 16) {
                reply.records.pop();
                reply.omitted++;
                return false;
            }
        }
        return true;
    });
    return reply;
}

function body(request, container, notes, start, end) {
    const item = notes ? container.notes.byId(request.locator) :
        container.events.byId(request.locator);
    const row = metadata(item, notes);
    const expected = new Date(request.at);
    if (row === null && !notes) throw Error("Event changed");
    const reply = { status: "ok", scope_id: request.scope_id, locator: request.locator,
        at: expected.toISOString(), text: null, clipped: false };
    if (row === null) return reply;
    const at = new Date(row.at);
    if (row.locator !== request.locator || +at !== +expected || !(start <= at && at < end)) {
        throw Error("Item changed");
    }
    let text;
    try {
        text = notes ? item.body() : item.description();
    } catch (error) {
        if (notes && error.errorNumber !== -1743) return reply;
        throw error;
    }
    if (text === null && !notes) text = "";
    if (typeof text !== "string") throw Error("Unexpected body");
    // Bound framing before returning it. Leave room for the ID and JSON escaping.
    reply.clipped = text.length > 8192;
    reply.text = text.slice(0, 8192).replace(/[\uD800-\uDBFF]$/, "");
    return reply;
}

function dispatch(request) {
    if (!Object.prototype.hasOwnProperty.call(APP_IDS, request.kind)) return { status: "unsupported" };
    const bundle = APP_IDS[request.kind];
    const notes = request.kind === "apple_notes";
    if (!permitted(bundle, request.foreground && ["check", "targets"].includes(request.operation),
                   request.uid)) {
        return { status: "denied" };
    }
    const app = Application(bundle);
    if (request.operation === "targets") {
        const targets = [];
        const complete = visit(notes ? app.folders : app.calendars, item => {
            targets.push({ id: containerId(item, notes), name: item.name() });
            return byteLength(JSON.stringify(targets)) < MAX_WIRE - 64;
        });
        return complete ? { status: "ok", targets: targets } : { status: "unsupported" };
    }
    const container = scope(app, notes, request.scope_id);
    if (request.operation === "check") return { status: "ok", scope_id: request.scope_id };
    const start = new Date(request.start);
    const end = new Date(request.end);
    if (!(start < end)) return { status: "unsupported" };
    if (request.operation === "metadata") return list(request, container, notes, start, end);
    if (request.operation === "body") return body(request, container, notes, start, end);
    return { status: "unsupported" };
}

function run() {
    try {
        const data = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
        const input = $.NSString.alloc.initWithDataEncoding(data, $.NSUTF8StringEncoding);
        return JSON.stringify(dispatch(JSON.parse(ObjC.unwrap(input))));
    } catch (error) {
        return JSON.stringify({ status: error.errorNumber === -1743 ? "denied" : "unsupported" });
    }
}
