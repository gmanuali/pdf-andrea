import base64
import os
import uuid
import pymupdf
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="PDF Drag & Drop Text Editor", page_icon="📄", layout="wide")

_COMPONENT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "drag_pdf_canvas")
_drag_canvas = components.declare_component("drag_pdf_canvas", path=_COMPONENT_DIR)

FONT_OPTIONS = {
    "Helvetica (Normale)": "helv",
    "Helvetica (Grassetto)": "hebo",
    "Times Roman (Normale)": "tiro",
    "Times Roman (Grassetto)": "tibo",
    "Courier (Normale)": "cour",
    "Courier (Grassetto)": "cobo",
}
INV_FONT_OPTIONS = {v: k for k, v in FONT_OPTIONS.items()}
BOX_PAD_W = 8.0
BOX_PAD_H = 12.0


def hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    hex_clean = hex_color.lstrip("#")
    return (
        int(hex_clean[0:2], 16) / 255.0,
        int(hex_clean[2:4], 16) / 255.0,
        int(hex_clean[4:6], 16) / 255.0,
    )


def wrap_text_lines(text: str, fontsize: float, fontname: str, max_width: float) -> list[str]:
    """Divide il testo in righe che rientrano nella larghezza disponibile."""
    lines = []
    for source_line in (text if text else "Nuovo testo").split("\n"):
        remaining = source_line
        while remaining and pymupdf.get_text_length(
            remaining, fontname=fontname, fontsize=fontsize
        ) > max_width:
            low, high = 1, len(remaining)
            fit_count = 0
            while low <= high:
                middle = (low + high) // 2
                candidate = remaining[:middle]
                if pymupdf.get_text_length(candidate, fontname=fontname, fontsize=fontsize) <= max_width:
                    fit_count = middle
                    low = middle + 1
                else:
                    high = middle - 1

            if fit_count == 0:
                fit_count = 1
            split_at = max(
                (index for index, character in enumerate(remaining[:fit_count]) if character.isspace()),
                default=-1,
            )
            if split_at > 0:
                lines.append(remaining[:split_at].rstrip())
                remaining = remaining[split_at:].lstrip()
            else:
                lines.append(remaining[:fit_count])
                remaining = remaining[fit_count:]
        lines.append(remaining)
    return lines


def estimate_box_dimensions(
    text: str, fontsize: float, fontname: str, page_w: float, page_h: float
) -> tuple[float, float]:
    """Calcola le dimensioni minime in punti PDF, andando a capo entro i limiti pagina."""
    max_line_w = max(1.0, page_w - BOX_PAD_W)
    lines = wrap_text_lines(text, fontsize, fontname, max_line_w)
    max_text_w = max(
        (pymupdf.get_text_length(line, fontname=fontname, fontsize=fontsize) for line in lines),
        default=0.0,
    )
    line_height = fontsize * 1.25
    total_h = max(fontsize + BOX_PAD_H, len(lines) * line_height + BOX_PAD_H)
    final_w = min(max(24.0, max_text_w + BOX_PAD_W), page_w)
    final_h = min(total_h, page_h)
    return round(final_w, 1), round(final_h, 1)


def build_final_pdf(base_bytes: bytes, boxes: list[dict]) -> bytes:
    doc = pymupdf.open(stream=base_bytes, filetype="pdf")
    try:
        for box in boxes:
            if not box["text"].strip():
                continue
            page_idx = box["page"] - 1
            if 0 <= page_idx < len(doc):
                page = doc[page_idx]
                pw, ph = float(page.rect.width), float(page.rect.height)
                auto_w, auto_h = estimate_box_dimensions(
                    box["text"],
                    float(box["fontsize"]),
                    box["fontname"],
                    pw,
                    ph,
                )
                lines = wrap_text_lines(
                    box["text"],
                    float(box["fontsize"]),
                    box["fontname"],
                    max(1.0, auto_w - BOX_PAD_W),
                )
                fontsize = float(box["fontsize"])
                extra_width = 0.0
                extra_height = 0.0
                growth_step = max(2.0, fontsize * 0.25)
                while True:
                    rect_width = min(auto_w + extra_width, pw)
                    rect_height = min(auto_h + extra_height, ph)
                    x = min(max(0.0, float(box["x"])), max(0.0, pw - rect_width))
                    y = min(max(0.0, float(box["y"])), max(0.0, ph - rect_height))
                    rect = pymupdf.Rect(x, y, x + rect_width, y + rect_height)
                    remaining_space = page.insert_textbox(
                        rect,
                        "\n".join(lines),
                        fontsize=fontsize,
                        fontname=box["fontname"],
                        color=hex_to_rgb01(box["color"]),
                        align=pymupdf.TEXT_ALIGN_LEFT,
                    )
                    if remaining_space >= 0:
                        break
                    if rect_width >= pw and rect_height >= ph:
                        raise ValueError(
                            f"Il testo del box {box['id']} è troppo lungo per la pagina {page_idx + 1}."
                        )
                    extra_width = min(extra_width + growth_step, pw - auto_w)
                    extra_height = min(
                        extra_height + growth_step,
                        ph - auto_h,
                    )
        return doc.tobytes(garbage=4, deflate=True)
    finally:
        doc.close()


@st.cache_data(show_spinner=False)
def get_page_png_base64(pdf_bytes: bytes, page_number: int, zoom: float) -> tuple[str, float, float]:
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        page = doc[page_number - 1]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        b64 = base64.b64encode(pix.tobytes("png")).decode("ascii")
        return b64, float(page.rect.width), float(page.rect.height)
    finally:
        doc.close()


st.title("📄 Editor PDF")

if "boxes" not in st.session_state:
    st.session_state.boxes = []
if "selected_box_id" not in st.session_state:
    st.session_state.selected_box_id = None
if "last_uploaded_name" not in st.session_state:
    st.session_state.last_uploaded_name = None

uploaded_file = st.file_uploader("Carica un file PDF", type=["pdf"])
if uploaded_file is None:
    st.info("Carica un PDF per iniziare a inserire e spostare riquadri di testo.")
    st.stop()

pdf_bytes = uploaded_file.getvalue()

if st.session_state.last_uploaded_name != uploaded_file.name:
    st.session_state.boxes = []
    st.session_state.selected_box_id = None
    st.session_state.last_uploaded_name = uploaded_file.name

meta_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
num_pages = len(meta_doc)
meta_doc.close()

col_left, col_right = st.columns([1, 1.5], gap="large")

with col_left:
    st.subheader("1. Pagina e Gestione Box")
    c_page, c_zoom = st.columns(2)
    with c_page:
        selected_page = int(
            st.number_input("Pagina", min_value=1, max_value=num_pages, value=1, step=1)
        )
    with c_zoom:
        zoom_scale = st.select_slider("Zoom anteprima", options=[0.8, 1.0, 1.2, 1.4, 1.6], value=1.2)

    page_b64, page_w, page_h = get_page_png_base64(pdf_bytes, selected_page, zoom_scale)

    if st.button("➕ Aggiungi nuovo box di testo", type="primary", use_container_width=True):
        page_boxes_count = sum(1 for b in st.session_state.boxes if b["page"] == selected_page)
        offset = (page_boxes_count % 8) * 22
        new_id = str(uuid.uuid4())[:8]
        init_text = "Nuovo testo"
        init_x = min(60.0 + offset, max(10.0, page_w - 140.0))
        init_y = min(60.0 + offset, max(10.0, page_h - 40.0))
        init_w, init_h = estimate_box_dimensions(init_text, 14, "helv", page_w, page_h)

        st.session_state.boxes.append(
            {
                "id": new_id,
                "page": selected_page,
                "text": init_text,
                "x": init_x,
                "y": init_y,
                "width": init_w,
                "height": init_h,
                "fontsize": 14,
                "fontname": "helv",
                "color": "#000000",
            }
        )
        st.session_state.selected_box_id = new_id
        st.rerun()

    st.divider()

    page_boxes = [b for b in st.session_state.boxes if b["page"] == selected_page]
    st.subheader(f"2. Modifica Box Selezionato ({len(page_boxes)} in pag. {selected_page})")

    if not page_boxes:
        st.info("Clicca su **➕ Aggiungi nuovo box di testo** per creare un riquadro trascinabile.")
    else:
        page_ids = [b["id"] for b in page_boxes]
        if st.session_state.selected_box_id not in page_ids:
            st.session_state.selected_box_id = page_ids[-1]

        box_labels = {
            b["id"]: f"Box #{idx + 1}: {(b['text'].strip() or 'Vuoto')[:28]}"
            for idx, b in enumerate(page_boxes)
        }

        chosen_id = st.selectbox(
            "Seleziona box (oppure cliccalo direttamente sull'anteprima)",
            options=page_ids,
            index=page_ids.index(st.session_state.selected_box_id),
            format_func=lambda bid: box_labels[bid],
        )
        st.session_state.selected_box_id = chosen_id

        active_box = next(b for b in st.session_state.boxes if b["id"] == chosen_id)

        updated_text = st.text_area(
            "Testo del box (il box si adatta automaticamente e resta trascinabile)",
            value=active_box["text"],
            height=90,
            key=f"txt_{chosen_id}",
        )
        active_box["text"] = updated_text

        f1, f2, f3 = st.columns([2, 1, 1])
        with f1:
            current_font_label = INV_FONT_OPTIONS.get(active_box["fontname"], "Helvetica (Normale)")
            new_font_label = st.selectbox(
                "Carattere",
                options=list(FONT_OPTIONS.keys()),
                index=list(FONT_OPTIONS.keys()).index(current_font_label),
                key=f"font_{chosen_id}",
            )
            active_box["fontname"] = FONT_OPTIONS[new_font_label]
        with f2:
            active_box["fontsize"] = int(
                st.number_input(
                    "Pt",
                    min_value=6,
                    max_value=96,
                    value=int(active_box["fontsize"]),
                    step=1,
                    key=f"size_{chosen_id}",
                )
            )
        with f3:
            active_box["color"] = st.color_picker(
                "Colore",
                value=active_box["color"],
                key=f"col_{chosen_id}",
            )

        # Riallinea le dimensioni adattive al testo aggiornato
        new_w, new_h = estimate_box_dimensions(
            active_box["text"],
            float(active_box["fontsize"]),
            active_box["fontname"],
            page_w,
            page_h,
        )
        active_box["x"] = round(min(max(0.0, float(active_box["x"])), max(0.0, page_w - new_w)), 1)
        active_box["y"] = round(min(max(0.0, float(active_box["y"])), max(0.0, page_h - new_h)), 1)
        active_box["width"] = new_w
        active_box["height"] = new_h

        st.caption(
            f"Posizione: **X = {active_box['x']:.1f} pt**, **Y = {active_box['y']:.1f} pt** | "
            f"Dimensione adattiva: **{active_box['width']:.1f} × {active_box['height']:.1f} pt**"
        )

        if st.button("🗑️ Elimina questo box", use_container_width=True):
            st.session_state.boxes = [b for b in st.session_state.boxes if b["id"] != chosen_id]
            st.session_state.selected_box_id = None
            st.rerun()

    st.divider()
    final_pdf_bytes = build_final_pdf(pdf_bytes, st.session_state.boxes)
    out_filename = uploaded_file.name.rsplit(".", 1)[0] + "_modificato.pdf"
    st.download_button(
        label="⬇️ Scarica PDF",
        data=final_pdf_bytes,
        file_name=out_filename,
        mime="application/pdf",
        type="primary",
        use_container_width=True,
    )

with col_right:
    st.subheader("Anteprima Interattiva (box adattivi al testo, trascinabili)")
    page_boxes = [b for b in st.session_state.boxes if b["page"] == selected_page]

    canvas_event = _drag_canvas(
        bg_base64=page_b64,
        boxes=page_boxes,
        selected_id=st.session_state.selected_box_id,
        scale=zoom_scale,
        sync_auto_size=False,
        key=f"canvas_page_{selected_page}",
    )

    if isinstance(canvas_event, dict) and "boxes" in canvas_event:
        returned_map = {b["id"]: b for b in canvas_event["boxes"]}
        changed = False

        for b in st.session_state.boxes:
            if b["id"] in returned_map:
                rb = returned_map[b["id"]]
                if b["x"] != rb["x"] or b["y"] != rb["y"]:
                    b["x"] = rb["x"]
                    b["y"] = rb["y"]
                    changed = True

        new_sel = canvas_event.get("selected_id")
        if new_sel and new_sel != st.session_state.selected_box_id:
            st.session_state.selected_box_id = new_sel
            changed = True

        if changed:
            st.rerun()