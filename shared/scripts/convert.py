"""Change an app whose guides are Markdown files (template 4 and 5) into one whose guides are page drafts.

No text is converted here. The app keeps its flows, facts and answers, and its Markdown files stay where they are,
as `markdown` in the app state: agents write the missing pages from them and from the code. Pages that somebody already
wrote (/app-docs:page of version 4) count as written from the code as it is now.

What the old guides leave behind is for a person to delete: `old_files` in the repo, `old_docmost_pages` on the server.
"""
import docs_tool as dt
import flow_levels
import page_files

OWN_SECTIONS = ("app-flow", dt.DATA_SECTION)       # sections that pages still have; the start page takes the others in


def _new_section(section_id):
    return section_id if section_id in OWN_SECTIONS or section_id.startswith("app-flow/") else page_files.START_PAGE


def waits(app_state):
    return not dt.has_pages(app_state)


def to_pages(repo, app_state):
    """Change `app_state`. Returns the hand-written blocks of the Markdown guides, {"dev" or "op": {section id: [text]}}."""
    blocks = dt.keep_blocks(repo, app_state)
    app_state["markdown"] = app_state.pop("docs", {})
    app_state.pop("split", None)
    app_state["template_version"] = dt.TEMPLATE_VERSION
    old, sections = app_state.get("sections", {}), {}
    start_files = set()
    for key, section in old.items():
        section_id = key.split(":", 1)[1]
        if _new_section(section_id) == section_id:
            sections[key] = section
        else:
            start_files |= set(section.get("files", []))
    app_state["sections"] = sections
    for error in app_state.get("open_errors", []):
        error["section"] = _new_section(error["section"])
    missing = set(dt.missing_sections(repo, app_state))
    flows = app_state.get("flows", [])
    written = {"app-flow/%s" % f["id"]: f for f in flow_levels.active(flows) if flow_levels.has_page(f, flows)}
    files = {}
    if page_files.START_PAGE not in missing:
        files.update({"dev:index": start_files, "op:index": start_files})
    for section_id in set(written) - missing:
        files.update({kind + section_id: () for kind in ("dev:", "op:")})
    dt.record_sections(repo, app_state, set(files), files)
    for section_id in set(written) - missing:
        for kind in ("dev:", "op:"):
            sections[kind + section_id].update(flow_levels.section_record(written[section_id], app_state["flows"]))
    dt._stamp(repo, app_state)
    return blocks


def old_files(repo, app_state):
    """The committed files and folders of the Markdown guides, repo-relative, once every page is there and nothing reads them."""
    if waits(app_state) or not app_state.get("markdown") or dt.missing_sections(repo, app_state):
        return []
    app_id = app_state["app_id"]
    paths = sorted(app_state["markdown"].values()) + ["docs/%s/diagrams" % app_id, "docs/.docgen/specs/%s" % app_id]
    return [path for path in paths if dt.git(repo, "ls-files", "--", path).strip()]


def old_docmost_pages(holder, app_ids=None):
    """Take the Docmost pages of these apps (None: all pages) out of `holder`, a state.json or a workspace file: versions
    before 6 published them, and nothing updates them now. Returns their addresses, without the pages below another one."""
    pages = holder.get("docmost", {}).get("pages", {})
    old = [key for key in sorted(pages) if app_ids is None or key.split("/")[0] in app_ids]
    urls = {key: pages.pop(key).get("url") for key in old}
    addresses = [url for key, url in urls.items() if url and ("/" not in key or not urls.get(key.split("/")[0]))]
    if not pages:
        holder.pop("docmost", None)
    return addresses
