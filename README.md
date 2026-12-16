# Paginador de Processos (Padrão A4 + Rubrica Transparente)

[![Baixar para Windows](https://img.shields.io/badge/Baixar_Programa-Windows_\(.exe\)-0078D6?style=for-the-badge&logo=windows)](../../releases/latest/download/PaginadorProcessos.exe) ![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white) ![Plataforma](https://img.shields.io/badge/Plataforma-Windows_10%2F11-0078D6?style=for-the-badge) ![Offline](https://img.shields.io/badge/Funcionamento-100%25_Offline-2EA44F?style=for-the-badge)

Ferramenta desktop **100% offline** para Windows desenvolvida para automatizar a juntada, a padronização em folha A4 e a paginação de documentos digitalizados, aplicando carimbo institucional configurável com campo de rubrica e suporte à inserção de assinatura com fundo transparente.

---

## Principais Funcionalidades

* **Juntada e Ordenação Natural:** Importa múltiplos arquivos (`PDF`, `JPG`, `JPEG`, `PNG`) ou pastas inteiras de uma só vez, ordenando automaticamente na sequência numérica natural (ex.: `doc2` antes de `doc10`) e permitindo mover ou remover páginas antes de gerar o arquivo final.
* **Padronização em A4 Branco para Impressão:** Converte automaticamente imagens e documentos de tamanhos menores ou irregulares para o padrão **A4 Retrato (210 × 297 mm)** com fundo branco sólido, permitindo ajustar o conteúdo às margens ou mantê-lo centralizado em seu tamanho original.
* **Preservação de Texto (OCR) e Orientação:** Mantém intactas as camadas de texto pesquisável (OCR) dos PDFs originais e corrige automaticamente a rotação (EXIF) de documentos fotografados pelo celular.
* **Carimbo de Paginação Personalizável:** Permite escolher o canto da folha, margens em milímetros, tamanho da fonte, negrito, fundo branco e borda discreta, seguindo a hierarquia:
  1. **Topo:** Numeração sequencial da folha (`Fls. 01`, `Fls. 001`, `Pág. 1 de 10`, etc.) com número inicial configurável.
  2. **Meio:** Número do processo fixo em todas as páginas.
  3. **Base:** Campo retangular em branco dedicado à rubrica manual ou digital.
* **Rubrica Digital Transparente:** Permite selecionar a foto ou imagem da assinatura de qualquer pessoa, removendo o fundo do papel e sombras automaticamente, com prévia visual em tempo real, rotação de 90° e ajuste fino de altura em milímetros.
* **Segurança e Privacidade:** Todo o processamento ocorre localmente no computador, sem envio de documentos para servidores externos e sem alterar ou sobrescrever os arquivos originais.

---

## Como Baixar e Usar

### Opção 1: Executável Pronto para Windows (Recomendado)

Não é necessário instalar Python nem configurar dependências:

1. Clique no botão azul **"Baixar Programa"** no topo desta página (ou acesse a aba **Releases** na lateral direita).
2. Baixe o arquivo **`PaginadorProcessos.exe`**.
3. Dê dois cliques para abrir o programa.

   > **Nota:** Na primeira execução, o *Windows Defender SmartScreen* pode exibir um alerta por se tratar de um aplicativo independente. Basta clicar em **Mais informações** e depois em **Executar assim mesmo**.

### Opção 2: Executar pelo Código-Fonte (Python)

Caso prefira rodar diretamente via Python:

1. Baixe os arquivos deste repositório em **Code > Download ZIP** (ou clone via Git) e extraia a pasta.
2. Abra o terminal (**CMD** ou **PowerShell**) dentro da pasta do projeto e instale as bibliotecas necessárias:

   ```bash
   python -m pip install -r requirements.txt
   ```
3. Execute o programa:

   ```bash
   python paginador_processos.py
   ```

---

## Passo a Passo Rápido

1. **Adicione os documentos:** Clique em *Adicionar arquivos...* ou *Adicionar pasta...* e confira a sequência na lista (use os botões *Subir* e *Descer* se precisar ajustar a ordem).
2. **Configure a assinatura (opcional):** Na seção 2, selecione a foto da assinatura desejada, confira na caixa **Prévia transparente** se o fundo foi removido corretamente e gire 90° se necessário. Se deixar vazio, o carimbo sairá com o espaço em branco para assinatura manual após a impressão.
3. **Preencha os dados do carimbo:** Informe o formato da numeração, o número inicial da folha, o número do processo e o padrão de ajuste A4.
4. **Gere o PDF:** Clique em **Gerar PDF Paginado (Padrão A4)...**, escolha onde salvar e abra o documento final pronto para arquivamento ou impressão.

---

## Como Gerar o Executável (`.exe`)

Se você alterar o código-fonte e quiser compilar uma nova versão portátil para Windows:

```bash
python -m pip install pyinstaller
python -m PyInstaller --clean --noconfirm --onefile --noconsole --collect-all pymupdf --name "PaginadorProcessos" paginador_processos.py
```

O novo executável será gerado dentro da pasta `dist/PaginadorProcessos.exe`.

---

## Estrutura do Projeto

```text
paginador-processos/
├── paginador_processos.py   # Código-fonte completo (interface gráfica e motor PDF/A4)
├── requirements.txt         # Dependências do projeto (PyMuPDF e Pillow)
├── .gitignore               # Regras para ignorar arquivos temporários e PDFs locais
├── LICENSE                  # Licença MIT
└── README.md                # Documentação do repositório
```

---

## Licença

Distribuído sob a licença **MIT**. Sinta-se à vontade para utilizar, modificar e compartilhar.
