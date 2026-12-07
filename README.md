# kannada-legacy-font-rescuer
An intelligent Kannada document recovery system that converts legacy-encoded, corrupted and scanned PDFs into searchable Unicode documents using font conversion, OCR, AI verification and RAG.

## Scanned Kannada PDF OCR

Install the optional PDF dependency and ensure Tesseract has the Kannada and
English language data installed:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ocr-pdf.txt
.\.venv\Scripts\python.exe scripts\demo_ocr.py --pdf input.pdf `
  --output-searchable output_searchable.pdf `
  --output-reconstructed output_reconstructed.pdf --dpi 300
```

The searchable output adds an invisible Unicode layer to the original PDF;
page artwork, tables, dimensions, orientation, and order remain unchanged.
The experimental reconstructed output reflows the detected paragraphs and
tables into a text-based PDF using Microsoft Edge or Chrome and a
Kannada-capable font. Its spacing, line wrapping, and visual fidelity can
differ from the source. If Unicode extraction validation fails, the
reconstructed output is withheld and a warning is reported; the searchable PDF
remains available. Set `KANNADA_OCR_BROWSER` when the browser executable is not
on `PATH` or in a standard Windows installation folder.

Nirmala is used by default from `C:\Windows\Fonts\Nirmala.ttc`. On other
platforms, pass `--font path\to\Kannada.ttf` or use the Python
`process_pdf(..., font_path=...)` API with a local Kannada-capable font. OCR
output is not verified ground truth. The primary PDF text layer is checked for
exact word searches, but some complex Kannada forms may still be split by a PDF
reader's text extraction; review any warnings and validate search/copy in the
target reader. The reconstructed PDF is also checked for Unicode extraction,
but complex-script shaping and text selection remain viewer-dependent. See
[`docs/EVALUATION_PROTOCOL.md`](docs/EVALUATION_PROTOCOL.md) for PDF artifact
checks and verified-reference CER evaluation.
