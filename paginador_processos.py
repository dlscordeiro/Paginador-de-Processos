# -*- coding: utf-8 -*-
"""
Paginador de Processos — juntada, padronização em A4 branco, carimbo e rubrica transparente.

100% offline, para Windows.
Dependências: PyMuPDF e Pillow -> python -m pip install PyMuPDF Pillow
"""

import io
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    import pymupdf as fitz
except ImportError:
    import fitz

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageTk

Image.MAX_IMAGE_PIXELS = None

EXTENSOES_PDF = {".pdf"}
EXTENSOES_IMG = {".jpg", ".jpeg", ".png"}
EXTENSOES_OK = EXTENSOES_PDF | EXTENSOES_IMG

A4_W, A4_H = 595.276, 841.890  # A4 Retrato em pontos (210 x 297 mm)
MM = 72.0 / 25.4               # 1 mm em pontos

CANTOS = {
    "Superior direito": ("sup", "dir"),
    "Superior esquerdo": ("sup", "esq"),
    "Inferior direito": ("inf", "dir"),
    "Inferior esquerdo": ("inf", "esq"),
}

FORMATOS_PRONTOS = [
    "Fls. {n:02d}",
    "Fls. {n:03d}",
    "Fls. {n}",
    "Fl. {n:02d}",
    "Pág. {n} de {total}",
]

MODOS_A4 = {
    "Ajustar ao A4 com margem (fundo branco)": "ajustar",
    "Manter tamanho original no centro do A4 branco": "original",
}


# =============================================================================
# MOTOR DE PROCESSAMENTO
# =============================================================================

def chave_natural(caminho):
    """Ordenação natural: 'doc2' vem antes de 'doc10'."""
    nome = os.path.basename(caminho)
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", nome)]


def validar_formato(fmt):
    """Testa o modelo de numeração da folha."""
    try:
        return True, fmt.format(n=1, total=10)
    except Exception as e:
        return False, f"formato inválido ({e})"


def preparar_imagem_assinatura(caminho_arquivo, auto_horizontal=True, rotacao_extra=0):
    """
    Extrai somente o traço da assinatura (caneta azul, preta ou PNG já transparente),
    remove o fundo do papel e sombras e recorta as margens vazias.
    Retorna (png_bytes, largura, altura, imagem_pil_rgba).
    """
    with Image.open(caminho_arquivo) as im:
        im = ImageOps.exif_transpose(im)

        if auto_horizontal and im.height > im.width:
            im = im.rotate(90, expand=True)

        if rotacao_extra % 360 != 0:
            im = im.rotate(rotacao_extra % 360, expand=True)

        # Se o arquivo já for um PNG com transparência real, preserva o canal alpha
        ja_transparente = False
        if im.mode in ("RGBA", "LA") or "transparency" in im.info:
            teste_rgba = im.convert("RGBA")
            min_alpha, max_alpha = teste_rgba.split()[3].getextrema()
            if min_alpha < 230 and max_alpha > 20:
                rgba = teste_rgba
                alpha = rgba.split()[3]
                ja_transparente = True

        if not ja_transparente:
            rgb = im.convert("RGB")
            # Estima a iluminação local do papel para eliminar sombras de foto e marcas d'água
            raio_blur = max(15, min(rgb.width, rgb.height) // 18)
            fundo_estimado = rgb.filter(ImageFilter.GaussianBlur(radius=raio_blur))
            diff_rgb = ImageChops.subtract(fundo_estimado, rgb)

            dr, dg, db = diff_rgb.split()
            intensidade_tinta = ImageChops.lighter(ImageChops.lighter(dr, dg), db)

            # Realça traços de caneta azul/violeta mesmo em papel mais escuro
            r, g, b = rgb.split()
            azul_extra = ImageChops.darker(ImageChops.subtract(b, r), ImageChops.subtract(b, g))
            mapa_tinta = ImageChops.lighter(intensidade_tinta, azul_extra)

            # Limiar: ignora textura do papel (< 38) e deixa o traço nítido
            alpha = mapa_tinta.point(lambda v: 0 if v < 38 else min(255, int((v - 38) * 4.5)))

            rgba = rgb.convert("RGBA")
            rgba.putalpha(alpha)

        bbox = alpha.getbbox()
        if bbox:
            pad = 6
            x0 = max(0, bbox[0] - pad)
            y0 = max(0, bbox[1] - pad)
            x1 = min(rgba.width, bbox[2] + pad)
            y1 = min(rgba.height, bbox[3] + pad)
            rgba = rgba.crop((x0, y0, x1, y1))

        buf = io.BytesIO()
        rgba.save(buf, format="PNG")
        return buf.getvalue(), rgba.width, rgba.height, rgba


def _eh_a4_retrato(w, h, tol=4.0):
    """True se a página já está no padrão A4 Retrato."""
    return abs(w - A4_W) <= tol and abs(h - A4_H) <= tol


def _eh_a4_qualquer(w, h, tol=4.0):
    """True se a página é A4 (retrato ou paisagem)."""
    return ((abs(w - A4_W) <= tol and abs(h - A4_H) <= tol) or
            (abs(w - A4_H) <= tol and abs(h - A4_W) <= tol))


def _criar_folha_a4_branca(doc, largura_origem, altura_origem, margem_mm, modo_a4, forcar_retrato):
    """Cria uma nova folha A4 com fundo branco sólido e calcula a área útil."""
    if forcar_retrato or altura_origem >= largura_origem:
        pw, ph = A4_W, A4_H
    else:
        pw, ph = A4_H, A4_W

    pagina = doc.new_page(width=pw, height=ph)
    pagina.draw_rect(pagina.rect, color=None, fill=(1, 1, 1), overlay=False)

    m = margem_mm * MM
    max_w = max(10.0, pw - 2 * m)
    max_h = max(10.0, ph - 2 * m)

    if modo_a4 == "original" and largura_origem <= max_w and altura_origem <= max_h:
        x0 = (pw - largura_origem) / 2.0
        y0 = (ph - altura_origem) / 2.0
        area = fitz.Rect(x0, y0, x0 + largura_origem, y0 + altura_origem)
    else:
        area = fitz.Rect(m, m, pw - m, ph - m)

    return pagina, area


def _adicionar_imagem(doc, caminho, margem_mm, modo_a4, forcar_retrato):
    """Insere imagem JPG/PNG centralizada em folha A4 com fundo branco."""
    with Image.open(caminho) as im:
        im_corrigida = ImageOps.exif_transpose(im)
        if im_corrigida.mode not in ("1", "L", "RGB"):
            if im_corrigida.mode in ("RGBA", "LA", "PA") or "transparency" in im_corrigida.info:
                fundo = Image.new("RGB", im_corrigida.size, (255, 255, 255))
                rgba = im_corrigida.convert("RGBA")
                fundo.paste(rgba, mask=rgba.split()[3])
                im_corrigida = fundo
            else:
                im_corrigida = im_corrigida.convert("RGB")

        dpi_x, dpi_y = im_corrigida.info.get("dpi", (150, 150))
        dpi_x = dpi_x if dpi_x and dpi_x > 0 else 150
        dpi_y = dpi_y if dpi_y and dpi_y > 0 else 150

        largura_pt = im_corrigida.width * 72.0 / dpi_x
        altura_pt = im_corrigida.height * 72.0 / dpi_y

        buf = io.BytesIO()
        im_corrigida.save(buf, format="JPEG", quality=95, subsampling=0)
        dados = buf.getvalue()

    pagina, area = _criar_folha_a4_branca(
        doc, largura_pt, altura_pt, margem_mm, modo_a4, forcar_retrato
    )
    pagina.insert_image(area, stream=dados, keep_proportion=True)


def _adicionar_pdf(doc, src, margem_mm, modo_a4, forcar_retrato):
    """Copia páginas A4 ou gera novas folhas A4 com fundo branco para páginas fora do padrão."""
    checar_a4 = _eh_a4_retrato if forcar_retrato else _eh_a4_qualquer

    for pno in range(src.page_count):
        pag_src = src[pno]
        w, h = pag_src.rect.width, pag_src.rect.height

        if checar_a4(w, h):
            doc.insert_pdf(src, from_page=pno, to_page=pno)
        else:
            pagina, area = _criar_folha_a4_branca(
                doc, w, h, margem_mm, modo_a4, forcar_retrato
            )
            try:
                pagina.show_pdf_page(area, src, pno, keep_proportion=True)
            except Exception:
                pix = pag_src.get_pixmap(dpi=300, alpha=False)
                pagina.insert_image(area, stream=pix.tobytes("png"), keep_proportion=True)


def _carimbar_pagina(pagina, texto_folha, processo, rubrica_espaco, rubrica_texto,
                     assinatura_dados, sig_altura_mm,
                     canto, mx_mm, my_mm, fundo, borda, tamanho, negrito):
    """
    Desenha o carimbo:
        ┌─────────────────────────────┐
        │           Fls. 01           │  <- 1º: Número da folha
        ├─────────────────────────────┤
        │    Processo nº 123/2026     │  <- 2º: Número do processo
        ├─────────────────────────────┤
        │ Rubrica:                    │  <- 3º: Campo branco c/ assinatura transparente
        │         [assinatura]        │
        └─────────────────────────────┘
    """
    f_norm = "hebo" if negrito else "helv"
    t_folha = float(tamanho)
    t_proc = max(7.0, tamanho * 0.85)
    t_rub_label = max(6.0, tamanho * 0.65)
    pad_x = max(5.0, tamanho * 0.50)
    pad_y = max(3.0, tamanho * 0.30)

    def larg(txt, fonte, tam):
        return fitz.Font(fonte).text_length(txt, fontsize=tam)

    linhas = [
        ("folha", texto_folha, f_norm, t_folha, t_folha * 1.25 + 2 * pad_y)
    ]

    if processo:
        txt_proc = f"Processo nº {processo}"
        linhas.append(("proc", txt_proc, f_norm, t_proc, t_proc * 1.25 + 2 * pad_y))

    if rubrica_espaco:
        altura_min_rub = (sig_altura_mm + 5.5) * MM if assinatura_dados else 13.0 * MM
        altura_rubrica = max(altura_min_rub, t_proc * 2.2)
        linhas.append(("rub", "Rubrica:", "helv", t_rub_label, altura_rubrica))

    larguras = [larg(txt, fonte, tam) for tipo, txt, fonte, tam, _ in linhas if tipo != "rub"]
    if rubrica_espaco:
        larguras.append(38.0 * MM)
        if rubrica_texto:
            larguras.append(larg(rubrica_texto, "helv", t_proc) + 10)

    bw = max(larguras) + 2 * pad_x
    bh = sum(item[4] for item in linhas)

    pw, ph = pagina.rect.width, pagina.rect.height
    vert, horiz = canto
    mx, my = mx_mm * MM, my_mm * MM

    x0 = mx if horiz == "esq" else pw - mx - bw
    y0 = my if vert == "sup" else ph - my - bh
    x0 = min(max(0.0, x0), max(0.0, pw - bw))
    y0 = min(max(0.0, y0), max(0.0, ph - bh))

    m = pagina.derotation_matrix
    rot = pagina.rotation
    try:
        pagina.wrap_contents()
    except Exception:
        pass

    P = lambda x, y: fitz.Point(x, y) * m
    caixa = fitz.Rect(x0, y0, x0 + bw, y0 + bh)

    if fundo or borda:
        pagina.draw_rect(
            caixa * m,
            color=(0.25, 0.25, 0.25) if borda else None,
            fill=(1, 1, 1) if fundo else None,
            width=0.7,
            overlay=True,
        )

    y = y0
    for i, (tipo, txt, fonte, tam, alt) in enumerate(linhas):
        if i > 0:
            pagina.draw_line(
                P(x0, y),
                P(x0 + bw, y),
                color=(0.25, 0.25, 0.25),
                width=0.5,
                overlay=True,
            )

        if tipo in ("folha", "proc"):
            x_txt = x0 + (bw - larg(txt, fonte, tam)) / 2.0
            base = y + alt / 2.0 + tam * 0.35
            pagina.insert_text(
                P(x_txt, base),
                txt,
                fontname=fonte,
                fontsize=tam,
                color=(0, 0, 0),
                rotate=rot,
                overlay=True,
            )
        else:
            rect_rub = fitz.Rect(x0 + 0.5, y + 0.5, x0 + bw - 0.5, y + alt - 0.5)
            pagina.draw_rect(rect_rub * m, color=None, fill=(1, 1, 1), overlay=True)

            base_label = y + tam + 2.5
            pagina.insert_text(
                P(x0 + 4.0, base_label),
                txt,
                fontname="helv",
                fontsize=tam,
                color=(0.35, 0.35, 0.35),
                rotate=rot,
                overlay=True,
            )

            if assinatura_dados is not None:
                sig_bytes, sig_w, sig_h = assinatura_dados
                topo_livre = y + tam + 3.5
                altura_livre = max(6.0, (y + alt - 2.0) - topo_livre)
                largura_livre = max(10.0, bw - 8.0)

                alvo_h = min(sig_altura_mm * MM, altura_livre)
                alvo_w = min(largura_livre, bw * 0.72)

                escala = min(alvo_w / sig_w, alvo_h / sig_h)
                draw_w = sig_w * escala
                draw_h = sig_h * escala

                sig_x0 = x0 + (bw - draw_w) / 2.0
                sig_y0 = topo_livre + (altura_livre - draw_h) / 2.0
                rect_sig = fitz.Rect(sig_x0, sig_y0, sig_x0 + draw_w, sig_y0 + draw_h)

                pagina.insert_image(
                    rect_sig * m,
                    stream=sig_bytes,
                    keep_proportion=True,
                    rotate=rot,
                    overlay=True,
                )

            if rubrica_texto:
                x_rub = x0 + (bw - larg(rubrica_texto, "helv", t_proc)) / 2.0
                base_rub = y + alt - 4.0
                pagina.insert_text(
                    P(x_rub, base_rub),
                    rubrica_texto,
                    fontname="helv",
                    fontsize=t_proc,
                    color=(0, 0, 0.55),
                    rotate=rot,
                    overlay=True,
                )
        y += alt


def gerar_pdf(arquivos, saida, fmt, inicio, canto, mx_mm, my_mm,
              fundo, borda, tamanho, negrito,
              processo="", rubrica_espaco=True, rubrica_texto="",
              assinatura_path="", sig_altura_mm=8.0, sig_auto_horiz=True, sig_rotacao=0,
              margem_ajuste_mm=10.0, modo_a4="ajustar", forcar_retrato=True,
              progresso=lambda pct, msg: None):
    """Junta, padroniza todas as páginas em A4 branco, carimba com rubrica e salva."""
    saida_abs = os.path.normcase(os.path.abspath(saida))
    if any(os.path.normcase(os.path.abspath(a)) == saida_abs for a in arquivos):
        raise ValueError("O arquivo de saída não pode ser igual a um arquivo de entrada.")

    assinatura_dados = None
    caminho_sig = assinatura_path.strip().strip('"')
    if rubrica_espaco and caminho_sig:
        if not os.path.isfile(caminho_sig):
            raise FileNotFoundError(
                f"O arquivo de assinatura selecionado não foi encontrado:\n'{caminho_sig}'"
            )
        progresso(2.0, "Extraindo assinatura transparente...")
        sig_bytes, sig_w, sig_h, _ = preparar_imagem_assinatura(
            caminho_sig, sig_auto_horiz, sig_rotacao
        )
        assinatura_dados = (sig_bytes, sig_w, sig_h)

    doc = fitz.open()
    try:
        total_arq = len(arquivos)
        for i, caminho in enumerate(arquivos, 1):
            nome = os.path.basename(caminho)
            progresso(5.0 + 45.0 * (i - 1) / total_arq, f"Padronizando A4 ({i}/{total_arq}): {nome}")
            try:
                ext = os.path.splitext(caminho)[1].lower()
                if ext in EXTENSOES_PDF:
                    with fitz.open(caminho) as src:
                        if src.needs_pass:
                            raise ValueError("PDF protegido por senha")
                        _adicionar_pdf(doc, src, margem_ajuste_mm, modo_a4, forcar_retrato)
                else:
                    _adicionar_imagem(doc, caminho, margem_ajuste_mm, modo_a4, forcar_retrato)
            except Exception as e:
                raise RuntimeError(f"Falha ao processar '{nome}': {e}") from e

        total_pag = doc.page_count
        if total_pag == 0:
            raise ValueError("Nenhuma página encontrada nos arquivos selecionados.")

        ultimo = inicio + total_pag - 1
        for idx in range(total_pag):
            texto = fmt.format(n=inicio + idx, total=ultimo)
            _carimbar_pagina(
                doc[idx], texto, processo.strip(), rubrica_espaco, rubrica_texto.strip(),
                assinatura_dados, sig_altura_mm,
                canto, mx_mm, my_mm, fundo, borda, tamanho, negrito
            )
            if idx % 5 == 0 or idx == total_pag - 1:
                progresso(50.0 + 48.0 * (idx + 1) / total_pag,
                          f"Paginando folha {idx + 1}/{total_pag}")

        progresso(98.0, "Salvando PDF padronizado...")
        doc.save(saida, garbage=3, deflate=True)
        progresso(100.0, f"Concluído: {total_pag} página(s) em A4.")
        return total_pag
    finally:
        doc.close()


# =============================================================================
# INTERFACE GRÁFICA (Tkinter)
# =============================================================================

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Paginador de Processos (Padrão A4 + Assinatura Transparente)")
        self.geometry("960x820")
        self.minsize(860, 760)

        self.arquivos = []
        self.fila = queue.Queue()
        self.pdf_final = None
        self.processando = False
        self.sig_rotacao = 0
        self._preview_tk = None

        self._montar_interface()
        self._atualizar_previa()
        self._atualizar_preview_assinatura()
        self.after(100, self._ler_fila)

    def _montar_interface(self):
        pad = {"padx": 8, "pady": 4}

        # --- 1. Lista de arquivos ---
        quadro_lista = ttk.LabelFrame(self, text="1. Documentos do processo (PDF, JPG, JPEG, PNG)")
        quadro_lista.pack(fill="both", expand=True, **pad)

        topo = ttk.Frame(quadro_lista)
        topo.pack(fill="both", expand=True, padx=6, pady=6)

        self.lista = tk.Listbox(topo, selectmode=tk.EXTENDED, activestyle="none", font=("Segoe UI", 10))
        barra = ttk.Scrollbar(topo, orient="vertical", command=self.lista.yview)
        self.lista.configure(yscrollcommand=barra.set)
        self.lista.pack(side="left", fill="both", expand=True)
        barra.pack(side="left", fill="y")

        botoes = ttk.Frame(topo)
        botoes.pack(side="left", fill="y", padx=(8, 0))
        for texto, cmd in [
            ("Adicionar arquivos...", self.adicionar_arquivos),
            ("Adicionar pasta...", self.adicionar_pasta),
            ("▲ Subir", self.subir),
            ("▼ Descer", self.descer),
            ("Remover", self.remover),
            ("Limpar lista", self.limpar),
            ("Ordenar A→Z (natural)", self.ordenar),
        ]:
            ttk.Button(botoes, text=texto, command=cmd, width=22).pack(pady=2)

        self.lbl_contagem = ttk.Label(quadro_lista, text="Nenhum arquivo carregado.")
        self.lbl_contagem.pack(anchor="w", padx=8, pady=(0, 6))

        # --- 2. Campo de Assinatura / Rubrica de Qualquer Pessoa ---
        quadro_sig = ttk.LabelFrame(self, text="2. Assinatura / Rubrica Transparente (opcional — escolha qualquer foto)")
        quadro_sig.pack(fill="x", **pad)

        self.v_assinatura_path = tk.StringVar(value="")
        self.v_sig_altura = tk.StringVar(value="8")
        self.v_sig_horiz = tk.BooleanVar(value=True)

        sig_esq = ttk.Frame(quadro_sig)
        sig_esq.pack(side="left", fill="both", expand=True, padx=8, pady=6)

        linha_arq_sig = ttk.Frame(sig_esq)
        linha_arq_sig.pack(fill="x", pady=(0, 6))

        ttk.Label(linha_arq_sig, text="Arquivo da assinatura:").pack(side="left")
        self.entry_sig = ttk.Entry(linha_arq_sig, textvariable=self.v_assinatura_path, width=42)
        self.entry_sig.pack(side="left", padx=(6, 6), fill="x", expand=True)

        ttk.Button(linha_arq_sig, text="Selecionar foto...", command=self.selecionar_assinatura).pack(side="left", padx=(0, 4))
        ttk.Button(linha_arq_sig, text="Girar 90°", command=self.girar_assinatura).pack(side="left", padx=(0, 4))
        ttk.Button(linha_arq_sig, text="Limpar", command=self.limpar_assinatura).pack(side="left")

        linha_op_sig = ttk.Frame(sig_esq)
        linha_op_sig.pack(fill="x")

        ttk.Label(linha_op_sig, text="Tamanho no carimbo (altura mm):").pack(side="left")
        ttk.Spinbox(linha_op_sig, textvariable=self.v_sig_altura, from_=4, to=18, increment=1, width=5).pack(side="left", padx=(6, 16))
        ttk.Checkbutton(
            linha_op_sig,
            text="Ajustar na horizontal automaticamente",
            variable=self.v_sig_horiz,
            command=self._atualizar_preview_assinatura,
        ).pack(side="left")

        # Caixa de prévia visual da assinatura extraída
        box_preview = ttk.LabelFrame(quadro_sig, text="Prévia transparente")
        box_preview.pack(side="right", padx=8, pady=4)

        self.lbl_preview_sig = tk.Label(
            box_preview,
            text="Sem assinatura\n(campo em branco)",
            width=24,
            height=3,
            bg="#ffffff",
            fg="#666666",
            font=("Segoe UI", 8),
            relief="solid",
            bd=1,
        )
        self.lbl_preview_sig.pack(padx=6, pady=4)

        # --- 3. Configurações do carimbo e padronização A4 ---
        cfg = ttk.LabelFrame(self, text="3. Carimbo de paginação e padronização A4")
        cfg.pack(fill="x", **pad)

        self.v_fmt = tk.StringVar(value=FORMATOS_PRONTOS[0])
        self.v_inicio = tk.StringVar(value="1")
        self.v_processo = tk.StringVar()
        self.v_rub_espaco = tk.BooleanVar(value=True)
        self.v_rub_texto = tk.StringVar()

        self.v_canto = tk.StringVar(value="Superior direito")
        self.v_mx = tk.StringVar(value="8")
        self.v_my = tk.StringVar(value="8")

        self.v_tam = tk.StringVar(value="12")
        self.v_negrito = tk.BooleanVar(value=True)
        self.v_fundo = tk.BooleanVar(value=True)
        self.v_borda = tk.BooleanVar(value=True)

        self.v_modo_a4 = tk.StringVar(value=list(MODOS_A4.keys())[0])
        self.v_margem_ajuste = tk.StringVar(value="10")
        self.v_forcar_retrato = tk.BooleanVar(value=True)

        # Linha 0: Formato da folha (topo)
        ttk.Label(cfg, text="Formato da folha (topo):").grid(row=0, column=0, sticky="e", padx=6, pady=4)
        ttk.Combobox(cfg, textvariable=self.v_fmt, values=FORMATOS_PRONTOS, width=24)\
            .grid(row=0, column=1, sticky="w", pady=4)
        ttk.Label(cfg, text="Número inicial:").grid(row=0, column=2, sticky="e", padx=6)
        ttk.Spinbox(cfg, textvariable=self.v_inicio, from_=0, to=99999, width=8)\
            .grid(row=0, column=3, sticky="w")
        self.lbl_previa = ttk.Label(cfg, text="", font=("Segoe UI", 9, "bold"))
        self.lbl_previa.grid(row=0, column=4, columnspan=2, sticky="w", padx=10)

        # Linha 1: Nº do processo (meio) e campo de rubrica (base)
        ttk.Label(cfg, text="Nº do processo (meio):").grid(row=1, column=0, sticky="e", padx=6, pady=4)
        ttk.Entry(cfg, textvariable=self.v_processo, width=27)\
            .grid(row=1, column=1, sticky="w", pady=4)
        ttk.Checkbutton(cfg, text="Incluir campo de rubrica (base)", variable=self.v_rub_espaco)\
            .grid(row=1, column=2, columnspan=2, sticky="w", padx=6)
        ttk.Label(cfg, text="Texto extra rubrica:").grid(row=1, column=4, sticky="e", padx=6)
        ttk.Entry(cfg, textvariable=self.v_rub_texto, width=12).grid(row=1, column=5, sticky="w")

        # Linha 2: Posição e Margens do carimbo
        ttk.Label(cfg, text="Posição do carimbo:").grid(row=2, column=0, sticky="e", padx=6, pady=4)
        ttk.Combobox(cfg, textvariable=self.v_canto, values=list(CANTOS), state="readonly", width=24)\
            .grid(row=2, column=1, sticky="w", pady=4)
        ttk.Label(cfg, text="Margem X (mm):").grid(row=2, column=2, sticky="e", padx=6)
        ttk.Spinbox(cfg, textvariable=self.v_mx, from_=0, to=100, increment=1, width=8)\
            .grid(row=2, column=3, sticky="w")
        ttk.Label(cfg, text="Margem Y (mm):").grid(row=2, column=4, sticky="e", padx=6)
        ttk.Spinbox(cfg, textvariable=self.v_my, from_=0, to=100, increment=1, width=8)\
            .grid(row=2, column=5, sticky="w")

        # Linha 3: Aparência do carimbo
        ttk.Label(cfg, text="Tamanho da fonte (pt):").grid(row=3, column=0, sticky="e", padx=6, pady=4)
        ttk.Spinbox(cfg, textvariable=self.v_tam, from_=6, to=48, width=8)\
            .grid(row=3, column=1, sticky="w", pady=4)
        ttk.Checkbutton(cfg, text="Negrito", variable=self.v_negrito).grid(row=3, column=2, sticky="w", padx=6)
        ttk.Checkbutton(cfg, text="Fundo branco", variable=self.v_fundo).grid(row=3, column=3, sticky="w")
        ttk.Checkbutton(cfg, text="Borda discreta", variable=self.v_borda).grid(row=3, column=4, sticky="w", padx=6)

        # Linha 4: Padronização de folhas menores / fora do A4
        ttk.Label(cfg, text="Folhas fora do A4:").grid(row=4, column=0, sticky="e", padx=6, pady=4)
        ttk.Combobox(cfg, textvariable=self.v_modo_a4, values=list(MODOS_A4.keys()), state="readonly", width=36)\
            .grid(row=4, column=1, columnspan=2, sticky="w", pady=4)
        ttk.Label(cfg, text="Margem A4 (mm):").grid(row=4, column=3, sticky="e", padx=6)
        ttk.Spinbox(cfg, textvariable=self.v_margem_ajuste, from_=0, to=50, increment=1, width=6)\
            .grid(row=4, column=4, sticky="w")
        ttk.Checkbutton(cfg, text="Forçar A4 Retrato", variable=self.v_forcar_retrato)\
            .grid(row=4, column=5, sticky="w", padx=4)

        for v in (self.v_fmt, self.v_inicio, self.v_processo):
            v.trace_add("write", lambda *_: self._atualizar_previa())

        # --- 4. Execução ---
        exe = ttk.LabelFrame(self, text="4. Gerar documento final")
        exe.pack(fill="x", **pad)
        self.barra = ttk.Progressbar(exe, maximum=100)
        self.barra.pack(fill="x", padx=8, pady=(8, 2))
        self.lbl_status = ttk.Label(exe, text="Pronto.")
        self.lbl_status.pack(anchor="w", padx=8)

        linha = ttk.Frame(exe)
        linha.pack(fill="x", padx=8, pady=8)
        self.btn_gerar = ttk.Button(linha, text="Gerar PDF Paginado (Padrão A4)...", command=self.gerar)
        self.btn_gerar.pack(side="left")
        self.btn_abrir = ttk.Button(linha, text="Abrir PDF final", command=self.abrir_pdf, state="disabled")
        self.btn_abrir.pack(side="left", padx=8)

    # ---------------------------------------------------------------- assinatura
    def selecionar_assinatura(self):
        arq = filedialog.askopenfilename(
            title="Selecione a foto ou imagem da assinatura",
            filetypes=[("Imagens de assinatura", "*.jpg *.jpeg *.png"), ("Todos os arquivos", "*.*")],
        )
        if arq:
            self.sig_rotacao = 0
            self.v_assinatura_path.set(arq)
            self._atualizar_preview_assinatura()

    def girar_assinatura(self):
        if not self.v_assinatura_path.get().strip():
            return
        self.sig_rotacao = (self.sig_rotacao + 90) % 360
        self._atualizar_preview_assinatura()

    def limpar_assinatura(self):
        self.sig_rotacao = 0
        self.v_assinatura_path.set("")
        self._atualizar_preview_assinatura()

    def _atualizar_preview_assinatura(self):
        caminho = self.v_assinatura_path.get().strip().strip('"')
        if not caminho or not os.path.isfile(caminho):
            self._preview_tk = None
            self.lbl_preview_sig.config(
                image="",
                text="Sem assinatura\n(campo em branco)",
                width=24,
                height=3,
            )
            return

        try:
            _, _, _, rgba = preparar_imagem_assinatura(
                caminho, self.v_sig_horiz.get(), self.sig_rotacao
            )
            prev = rgba.copy()
            prev.thumbnail((170, 52), Image.Resampling.LANCZOS)
            fundo_branco = Image.new("RGBA", (180, 58), (255, 255, 255, 255))
            pos_x = (180 - prev.width) // 2
            pos_y = (58 - prev.height) // 2
            fundo_branco.paste(prev, (pos_x, pos_y), prev)

            self._preview_tk = ImageTk.PhotoImage(fundo_branco)
            self.lbl_preview_sig.config(image=self._preview_tk, text="", width=180, height=58)
        except Exception:
            self._preview_tk = None
            self.lbl_preview_sig.config(
                image="",
                text="Erro ao ler imagem",
                width=24,
                height=3,
            )

    # ---------------------------------------------------------------- lista
    def _refresh_lista(self, selecionar=()):
        self.lista.delete(0, tk.END)
        for i, caminho in enumerate(self.arquivos, 1):
            self.lista.insert(tk.END, f"{i:03d}.  {os.path.basename(caminho)}")
        for i in selecionar:
            self.lista.selection_set(i)
        n = len(self.arquivos)
        self.lbl_contagem.config(text=f"{n} arquivo(s) carregado(s)." if n else "Nenhum arquivo carregado.")

    def _incluir(self, caminhos):
        existentes = {os.path.normcase(os.path.abspath(c)) for c in self.arquivos}
        novos = []
        for c in caminhos:
            chave = os.path.normcase(os.path.abspath(c))
            if os.path.splitext(c)[1].lower() in EXTENSOES_OK and chave not in existentes:
                existentes.add(chave)
                novos.append(c)
        self.arquivos.extend(sorted(novos, key=chave_natural))
        self._refresh_lista()

    def adicionar_arquivos(self):
        tipos = [("Documentos", "*.pdf *.jpg *.jpeg *.png"), ("Todos os arquivos", "*.*")]
        escolhidos = filedialog.askopenfilenames(title="Selecione os arquivos", filetypes=tipos)
        if escolhidos:
            self._incluir(escolhidos)

    def adicionar_pasta(self):
        pasta = filedialog.askdirectory(title="Selecione a pasta do processo")
        if pasta:
            self._incluir([os.path.join(pasta, f) for f in os.listdir(pasta)
                           if os.path.isfile(os.path.join(pasta, f))])

    def subir(self):
        sel = list(self.lista.curselection())
        if not sel or sel[0] == 0:
            return
        for i in sel:
            self.arquivos[i - 1], self.arquivos[i] = self.arquivos[i], self.arquivos[i - 1]
        self._refresh_lista([i - 1 for i in sel])

    def descer(self):
        sel = list(self.lista.curselection())
        if not sel or sel[-1] == len(self.arquivos) - 1:
            return
        for i in reversed(sel):
            self.arquivos[i + 1], self.arquivos[i] = self.arquivos[i], self.arquivos[i + 1]
        self._refresh_lista([i + 1 for i in sel])

    def remover(self):
        for i in reversed(self.lista.curselection()):
            del self.arquivos[i]
        self._refresh_lista()

    def limpar(self):
        if self.arquivos and messagebox.askyesno("Limpar", "Remover todos os arquivos da lista?"):
            self.arquivos.clear()
            self._refresh_lista()

    def ordenar(self):
        self.arquivos.sort(key=chave_natural)
        self._refresh_lista()

    # ---------------------------------------------------------------- parâmetros
    def _atualizar_previa(self):
        ok, txt = validar_formato(self.v_fmt.get())
        if ok:
            try:
                ini = int(self.v_inicio.get())
                txt = self.v_fmt.get().format(n=ini, total=ini + 9)
            except ValueError:
                pass
        proc = self.v_processo.get().strip()
        if ok and proc:
            txt = f"{txt}  ↓  Processo nº {proc}  ↓  [Rubrica]"
        self.lbl_previa.config(text=f"Ordem: {txt}", foreground="black" if ok else "#b00020")

    def _ler_parametros(self):
        ok, msg = validar_formato(self.v_fmt.get())
        if not ok:
            messagebox.showerror("Formato do carimbo", f"{msg}\n\nExemplos válidos:\n"
                                 "Fls. {n:02d}   |   Pág. {n} de {total}")
            return None
        if not self.v_processo.get().strip():
            messagebox.showwarning("Nº do processo", "Informe o número do processo (ele sairá abaixo do número da folha).")
            return None
        try:
            return dict(
                processo=self.v_processo.get().strip(),
                rubrica_espaco=self.v_rub_espaco.get(),
                rubrica_texto=self.v_rub_texto.get().strip(),
                assinatura_path=self.v_assinatura_path.get().strip(),
                sig_altura_mm=float(self.v_sig_altura.get().replace(",", ".")),
                sig_auto_horiz=self.v_sig_horiz.get(),
                sig_rotacao=self.sig_rotacao,
                margem_ajuste_mm=float(self.v_margem_ajuste.get().replace(",", ".")),
                modo_a4=MODOS_A4[self.v_modo_a4.get()],
                forcar_retrato=self.v_forcar_retrato.get(),
                fmt=self.v_fmt.get(),
                inicio=int(self.v_inicio.get()),
                canto=CANTOS[self.v_canto.get()],
                mx_mm=float(self.v_mx.get().replace(",", ".")),
                my_mm=float(self.v_my.get().replace(",", ".")),
                fundo=self.v_fundo.get(),
                borda=self.v_borda.get(),
                tamanho=float(self.v_tam.get().replace(",", ".")),
                negrito=self.v_negrito.get(),
            )
        except (ValueError, KeyError):
            messagebox.showerror("Configurações", "Verifique os campos numéricos "
                                 "(número inicial, margens, altura da assinatura e fonte).")
            return None

    # ---------------------------------------------------------------- execução
    def gerar(self):
        if self.processando:
            return
        if not self.arquivos:
            messagebox.showwarning("Sem arquivos", "Adicione ao menos um arquivo.")
            return
        params = self._ler_parametros()
        if params is None:
            return

        pasta_inicial = os.path.dirname(self.arquivos[0])
        saida = filedialog.asksaveasfilename(
            title="Salvar PDF consolidado em A4",
            defaultextension=".pdf",
            initialfile="Processo_Paginado_A4.pdf",
            initialdir=pasta_inicial,
            filetypes=[("PDF", "*.pdf")],
        )
        if not saida:
            return

        self.processando = True
        self.pdf_final = None
        self.btn_gerar.config(state="disabled")
        self.btn_abrir.config(state="disabled")
        self.barra["value"] = 0
        arquivos = list(self.arquivos)

        def trabalho():
            try:
                total = gerar_pdf(arquivos, saida, **params,
                                  progresso=lambda p, m: self.fila.put(("prog", p, m)))
                self.fila.put(("ok", saida, total))
            except Exception as e:
                self.fila.put(("erro", str(e)))

        threading.Thread(target=trabalho, daemon=True).start()

    def _ler_fila(self):
        try:
            while True:
                item = self.fila.get_nowait()
                if item[0] == "prog":
                    self.barra["value"] = item[1]
                    self.lbl_status.config(text=item[2])
                elif item[0] == "ok":
                    self.pdf_final = item[1]
                    self.processando = False
                    self.btn_gerar.config(state="normal")
                    self.btn_abrir.config(state="normal")
                    self.lbl_status.config(text=f"Concluído: {item[2]} páginas padronizadas em A4.")
                    if messagebox.askyesno("Concluído", f"PDF gerado em padrão A4 com {item[2]} páginas.\n\nAbrir agora?"):
                        self.abrir_pdf()
                elif item[0] == "erro":
                    self.processando = False
                    self.btn_gerar.config(state="normal")
                    self.barra["value"] = 0
                    self.lbl_status.config(text="Erro ao gerar o PDF.")
                    messagebox.showerror("Erro", item[1])
        except queue.Empty:
            pass
        self.after(100, self._ler_fila)

    def abrir_pdf(self):
        if not self.pdf_final or not os.path.exists(self.pdf_final):
            return
        if sys.platform.startswith("win"):
            os.startfile(self.pdf_final)
        elif sys.platform == "darwin":
            subprocess.run(["open", self.pdf_final])
        else:
            subprocess.run(["xdg-open", self.pdf_final])


def main():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    App().mainloop()


if __name__ == "__main__":
    main()