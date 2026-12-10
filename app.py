import hashlib
import re
import fitz  # PyMuPDF
from PIL import Image
import streamlit as st
from streamlit_drawable_canvas import st_canvas


def sanitizza_nome_file(nome: str) -> str:
    nome_pulito = re.sub(r'[\\/*?:"<>|]', "_", nome.strip())
    return re.sub(r"\s+", "_", nome_pulito)


def renderizza_pagina_pdf(pdf_bytes: bytes, num_pagina: int, scala: float = 1.5) -> Image.Image:
    """Converte una pagina PDF in immagine PIL per la preview."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pagina = doc[num_pagina]
    pix = pagina.get_pixmap(matrix=fitz.Matrix(scala, scala))
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    doc.close()
    return img


st.set_page_config(page_title="Compilazione Visuale PDF", layout="wide")
st.title("Anteprima PDF, posizionamento testo e salvataggio")

pdf_caricato = st.file_uploader("1. Carica il file PDF", type=["pdf"])

if pdf_caricato is not None:
    pdf_bytes = pdf_caricato.getvalue()
    id_pdf = hashlib.sha256(pdf_bytes).hexdigest()
    doc_info = fitz.open(stream=pdf_bytes, filetype="pdf")
    tot_pagine = len(doc_info)
    doc_info.close()

    col_preview = st.container()

    with col_preview:
        st.subheader("2. Seleziona i punti di inserimento sul PDF")
        pagina_scelta = st.number_input(
            "Pagina da visualizzare",
            min_value=1,
            max_value=tot_pagine,
            value=1,
            step=1,
        ) - 1

        scala_preview = 1.5
        img_pagina = renderizza_pagina_pdf(pdf_bytes, pagina_scelta, scala=scala_preview)

        st.caption(
            "Clicca sul PDF per aggiungere un punto di inserimento. Nella sidebar "
            "verrà creato un campo di testo per ogni punto selezionato."
        )

        chiave_punti = f"punti_salvati_pdf_{id_pdf}_pagina_{pagina_scelta}"
        if chiave_punti not in st.session_state:
            st.session_state[chiave_punti] = []

        chiave_canvas = f"canvas_punti_pag_{pagina_scelta}_{id_pdf}"
        chiave_disegno_iniziale = f"disegno_iniziale_pag_{pagina_scelta}_{id_pdf}"
        if st.session_state.get("canvas_punti_attivo") != chiave_canvas:
            st.session_state[chiave_disegno_iniziale] = {
                "objects": list(st.session_state[chiave_punti])
            }
            st.session_state["canvas_punti_attivo"] = chiave_canvas

        canvas_result = st_canvas(
            fill_color="rgba(255, 165, 0, 0.2)",
            stroke_width=2,
            stroke_color="#FF4B4B",
            background_image=img_pagina,
            update_streamlit=True,
            height=img_pagina.height,
            width=img_pagina.width,
            drawing_mode="point",
            initial_drawing=st.session_state[chiave_disegno_iniziale],
            key=chiave_canvas,
        )

        if canvas_result.json_data is not None:
            oggetti_punto = [
                obj for obj in canvas_result.json_data.get("objects", [])
                if str(obj.get("type", "")).lower() == "circle"
            ]
            # Aggiorna solo se ci sono oggetti oppure se l'utente ha svuotato il canvas
            if oggetti_punto or canvas_result.json_data.get("objects") == []:
                if oggetti_punto != st.session_state[chiave_punti]:
                    st.session_state[chiave_punti] = oggetti_punto
                    st.session_state.pop("pdf_generato_bytes", None)
                    st.session_state.pop("pdf_generato_nome", None)
                    st.session_state.pop("pdf_generato_id", None)

        punti = st.session_state[chiave_punti]
        st.info(f"Punti selezionati su questa pagina: **{len(punti)}**")

    with st.sidebar:
        st.subheader("3. Inserisci i dati e associa ai punti")
        if not punti:
            st.info("Seleziona almeno un punto sul PDF per creare i campi di testo.")

        with st.form(f"form_dati_pdf_{id_pdf}_{pagina_scelta}"):
            valori = [
                st.text_input(
                    f"Testo per il punto {idx + 1}",
                    key=f"campo_pdf_{id_pdf}_{pagina_scelta}_{idx}",
                )
                for idx in range(len(punti))
            ]
            font_size = st.slider(
                "Dimensione testo nel PDF",
                min_value=8,
                max_value=24,
                value=11,
            )
            nome_file_custom = st.text_input(
                "Nome file di salvataggio (senza .pdf)",
                placeholder="Lascia vuoto per usare documento_compilato",
            )
            salva = st.form_submit_button(
                "Genera anteprima PDF",
                disabled=not punti,
            )

        if salva:
            st.session_state.pop("pdf_generato_bytes", None)
            st.session_state.pop("pdf_generato_nome", None)
            st.session_state.pop("pdf_generato_id", None)

            campi_compilati = [
                (idx, valore.strip())
                for idx, valore in enumerate(valori)
                if valore.strip()
            ]

            if not campi_compilati:
                st.error("Inserisci almeno un testo prima di generare l'anteprima.")
            else:
                doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                pagina = doc[pagina_scelta]

                for idx, valore in campi_compilati:
                    punto = punti[idx]
                    x = (
                        punto["left"]
                        + punto["radius"]
                        + punto.get("strokeWidth", 0) / 2
                    ) / scala_preview
                    y = punto["top"] / scala_preview

                    pagina.insert_text(
                        (x, y),
                        valore,
                        fontsize=font_size,
                        fontname="helv",
                        color=(0, 0, 0),
                    )

                base_nome = nome_file_custom.strip() or "documento_compilato"
                nome_sicuro = sanitizza_nome_file(base_nome)
                st.session_state["pdf_generato_bytes"] = doc.tobytes()
                st.session_state["pdf_generato_nome"] = f"{nome_sicuro}.pdf"
                st.session_state["pdf_generato_id"] = id_pdf
                doc.close()

        if st.session_state.get("pdf_generato_id") == id_pdf:
            st.success("Anteprima pronta. Puoi scaricare il PDF compilato.")
            st.download_button(
                "Scarica PDF compilato",
                data=st.session_state["pdf_generato_bytes"],
                file_name=st.session_state["pdf_generato_nome"],
                mime="application/pdf",
                key=f"download_pdf_{id_pdf}",
            )

    if st.session_state.get("pdf_generato_id") == id_pdf:
        st.subheader("Anteprima del PDF compilato")
        img_finale = renderizza_pagina_pdf(
            st.session_state["pdf_generato_bytes"], pagina_scelta, scala=1.2
        )
        st.image(img_finale, caption="PDF compilato", use_container_width=True)