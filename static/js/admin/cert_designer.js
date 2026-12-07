/* Visual Studio E-Certificate Canvas Designer (2D X/Y drag & bidirectional Django Form Sync) */

(function () {
  function initStudio() {
    const modal = document.getElementById('cert-fullscreen-modal');
    if (!modal) return;

    const btnOpenModal = document.getElementById('btn-open-fullscreen-modal');
    const btnOpenText = document.getElementById('btn-open-fullscreen-text');
    const inlineStage = document.getElementById('cert-inline-stage-wrapper');
    const btnCloseX = document.getElementById('btn-close-modal-x');
    const btnCloseApply = document.getElementById('btn-close-modal-apply');
    const btnAutoCenter = document.getElementById('modal-btn-auto-center');

    const inlineImg = document.getElementById('cert-inline-stage-img');
    const modalImg = document.getElementById('cert-modal-stage-img');
    const modalBlankSheet = document.getElementById('cert-modal-blank-sheet');
    const emptyMsg = document.getElementById('cert-empty-msg');

    const inputImg = document.querySelector('input[type="file"][name="cert_template"]') || document.querySelector('input[name="cert_template"]');
    const inputPosterImg = document.querySelector('input[type="file"][name="image"]') || document.querySelector('input[name="image"]');
    const posterPreviewImg = document.getElementById('seminar-poster-preview-img');
    const posterPreviewEmpty = document.getElementById('seminar-poster-preview-empty');

    inputPosterImg?.addEventListener('change', (e) => {
      const file = e.target.files?.[0];
      if (!file || !posterPreviewImg) return;
      const reader = new FileReader();
      reader.onload = (evt) => {
        posterPreviewImg.src = evt.target.result;
        posterPreviewImg.style.display = 'block';
        if (posterPreviewEmpty) posterPreviewEmpty.style.display = 'none';
      };
      reader.readAsDataURL(file);
    });
    const inputNameX = document.querySelector('input[name="cert_name_pos_x"]') || document.getElementById('id_cert_name_pos_x');
    const inputNameY = document.querySelector('input[name="cert_name_pos_y"]') || document.getElementById('id_cert_name_pos_y');
    const inputNimX = document.querySelector('input[name="cert_nim_pos_x"]') || document.getElementById('id_cert_nim_pos_x');
    const inputNimY = document.querySelector('input[name="cert_nim_pos_y"]') || document.getElementById('id_cert_nim_pos_y');
    const inputNumberX = document.querySelector('input[name="cert_number_pos_x"]') || document.getElementById('id_cert_number_pos_x');
    const inputNumberY = document.querySelector('input[name="cert_number_pos_y"]') || document.getElementById('id_cert_number_pos_y');

    const inputNameFontSize = document.querySelector('input[name="cert_name_font_size"]') || document.getElementById('id_cert_name_font_size');
    const inputNameColor = document.querySelector('input[name="cert_name_color"]') || document.getElementById('id_cert_name_color');
    const selectFontFamily = document.querySelector('select[name="cert_font_family"]') || document.getElementById('id_cert_font_family');
    const inputShowNim = document.querySelector('input[name="cert_show_nim"]') || document.getElementById('id_cert_show_nim');
    const inputShowNumber = document.querySelector('input[name="cert_show_number"]') || document.getElementById('id_cert_show_number');
    const inputNumberTemplate = document.querySelector('input[name="cert_number_template"]') || document.getElementById('id_cert_number_template');
    const inputShowQr = document.querySelector('input[name="cert_show_qr"]') || document.getElementById('id_cert_show_qr');
    const inputQrX = document.querySelector('input[name="cert_qr_pos_x"]') || document.getElementById('id_cert_qr_pos_x');
    const inputQrY = document.querySelector('input[name="cert_qr_pos_y"]') || document.getElementById('id_cert_qr_pos_y');

    const sliderNameX = document.getElementById('modal-slider-name-x');
    const sliderNameY = document.getElementById('modal-slider-name-y');
    const sliderNimX = document.getElementById('modal-slider-nim-x');
    const sliderNimY = document.getElementById('modal-slider-nim-y');
    const sliderNumberX = document.getElementById('modal-slider-number-x');
    const sliderNumberY = document.getElementById('modal-slider-number-y');
    const sliderFontSize = document.getElementById('modal-slider-font-size');
    const lblFontSize = document.getElementById('modal-lbl-font-size');
    const pickerColor = document.getElementById('modal-picker-color');
    const inputColorHex = document.getElementById('modal-input-color-hex');
    const modalSelectFont = document.getElementById('modal-select-font-family');
    const modalChkShowNim = document.getElementById('modal-chk-show-nim');
    const modalNimWrap = document.getElementById('modal-nim-controls-wrap');
    const modalChkShowNumber = document.getElementById('modal-chk-show-number');
    const modalNumberWrap = document.getElementById('modal-number-controls-wrap');
    const modalInputNumberTpl = document.getElementById('modal-input-cert-number-tpl');
    const modalChkShowQr = document.getElementById('modal-chk-show-qr');
    const modalQrWrap = document.getElementById('modal-qr-controls-wrap');
    const sliderQrX = document.getElementById('modal-slider-qr-x');
    const sliderQrY = document.getElementById('modal-slider-qr-y');
    const btnPreviewRealPdf = document.getElementById('btn-preview-real-pdf');

    const inlineElNumber = document.getElementById('cert-inline-el-number');
    const inlineElName = document.getElementById('cert-inline-el-name');
    const inlineElNim = document.getElementById('cert-inline-el-nim');
    const inlineElQr = document.getElementById('cert-inline-el-qr');

    const modalElNumber = document.getElementById('cert-modal-el-number');
    const modalElName = document.getElementById('cert-modal-el-name');
    const modalElNim = document.getElementById('cert-modal-el-nim');
    const modalElQr = document.getElementById('cert-modal-el-qr');

    let naturalWidth = 1920;
    let naturalHeight = 1080;

    function clamp(val, min, max) {
      return Math.max(min, Math.min(max, val));
    }

    function parsePct(val, fallback = 50) {
      if (val === undefined || val === null || val === '') return fallback;
      const parsed = parseInt(String(val).replace('%', '').trim(), 10);
      return Number.isNaN(parsed) ? fallback : clamp(parsed, 0, 100);
    }

    function parseCoordinate(val, total) {
      if (val === undefined || val === null || val === '') return Math.round(total * 0.5);
      const raw = String(val).trim();
      if (raw.endsWith('%')) {
        const pct = parseFloat(raw.replace('%', ''));
        return Math.round(((Number.isNaN(pct) ? 50 : pct) / 100) * total);
      }
      const px = parseFloat(raw.replace('px', ''));
      return Number.isNaN(px) ? Math.round(total * 0.5) : Math.round(px);
    }

    function resolveFontStyle(fontFamily) {
      const f = String(fontFamily || '').toLowerCase();
      let fontStack = 'Arial, sans-serif';
      if (f.includes('times')) fontStack = '"Times New Roman", Times, serif';
      else if (f.includes('calibri')) fontStack = 'Calibri, Candara, Segoe, "Segoe UI", sans-serif';
      const weight = (f.endsWith('b') || f.includes('bold') || f.includes('bd')) ? 'bold' : 'normal';
      return { fontStack, weight };
    }

    function hasLoadedImage(imgEl) {
      return Boolean(imgEl && imgEl.getAttribute('src') && imgEl.naturalWidth > 0 && imgEl.naturalHeight > 0);
    }

    function getModalCanvasEl() {
      return hasLoadedImage(modalImg) ? modalImg : (modalBlankSheet || modalImg);
    }

    function applyCanvasLayer(surfaceEl, elName, elNim, elNumber, elQr, state, minFontPx) {
      if (!surfaceEl || !surfaceEl.clientHeight) return;
      const scale = surfaceEl.clientHeight / naturalHeight;
      if (elName) {
        elName.style.left = `${state.nameX}%`;
        elName.style.top = `${state.nameY * scale}px`;
      }
      if (elNim) {
        elNim.style.left = `${state.nimX}%`;
        elNim.style.top = `${state.nimY * scale}px`;
        elNim.style.display = state.showNim ? 'block' : 'none';
      }
      if (elNumber) {
        elNumber.style.left = `${state.numberX}%`;
        elNumber.style.top = `${state.numberY * scale}px`;
        elNumber.style.display = state.showNumber ? 'block' : 'none';
      }
      if (elQr) {
        elQr.style.left = `${state.qrX}%`;
        elQr.style.top = `${state.qrY * scale}px`;
        elQr.style.display = state.showQr ? 'block' : 'none';
      }

      const nameText = elName?.querySelector('.cert-val-name');
      if (nameText) {
        nameText.style.fontSize = `${Math.max(minFontPx, Math.round(state.fontSize * scale))}px`;
        nameText.style.color = state.color;
        nameText.style.fontFamily = state.fontStack;
        nameText.style.fontWeight = state.weight;
      }
    }

    function syncAll() {
      const currentFontFamily = selectFontFamily ? selectFontFamily.value : 'arialbd.ttf';
      const { fontStack, weight } = resolveFontStyle(currentFontFamily);
      const state = {
        nameX: parsePct(inputNameX?.value, 50),
        nameY: inputNameY ? parseCoordinate(inputNameY.value, naturalHeight) : Math.round(naturalHeight * 0.52),
        nimX: parsePct(inputNimX?.value, 50),
        nimY: inputNimY ? parseCoordinate(inputNimY.value, naturalHeight) : Math.round(naturalHeight * 0.58),
        numberX: parsePct(inputNumberX?.value, 50),
        numberY: inputNumberY ? parseCoordinate(inputNumberY.value, naturalHeight) : Math.round(naturalHeight * 0.30),
        fontSize: inputNameFontSize ? (parseFloat(inputNameFontSize.value) || 52) : 52,
        color: inputNameColor ? (inputNameColor.value || '#1e293b') : '#1e293b',
        showNim: inputShowNim ? inputShowNim.checked : true,
        showNumber: inputShowNumber ? inputShowNumber.checked : true,
        numberTpl: inputNumberTemplate ? (inputNumberTemplate.value || 'UMS/LIB-SEM/2026/{num:03d}') : 'UMS/LIB-SEM/2026/001',
        showQr: inputShowQr ? inputShowQr.checked : false,
        qrX: parsePct(inputQrX?.value, 85),
        qrY: inputQrY ? parseCoordinate(inputQrY.value, naturalHeight) : Math.round(naturalHeight * 0.72),
        fontStack,
        weight,
      };

      if (sliderNameX) sliderNameX.value = state.nameX;
      if (sliderNameY) sliderNameY.value = state.nameY;
      if (sliderNimX) sliderNimX.value = state.nimX;
      if (sliderNimY) sliderNimY.value = state.nimY;
      if (sliderNumberX) sliderNumberX.value = state.numberX;
      if (sliderNumberY) sliderNumberY.value = state.numberY;
      if (sliderQrX) sliderQrX.value = state.qrX;
      if (sliderQrY) sliderQrY.value = state.qrY;
      if (sliderFontSize) sliderFontSize.value = state.fontSize;
      if (lblFontSize) lblFontSize.textContent = `${state.fontSize}px`;
      if (pickerColor) pickerColor.value = state.color.startsWith('#') ? state.color : '#1e293b';
      if (inputColorHex) inputColorHex.value = state.color;
      if (modalSelectFont) modalSelectFont.value = currentFontFamily;
      if (modalChkShowNim) modalChkShowNim.checked = state.showNim;
      if (modalNimWrap) modalNimWrap.style.display = state.showNim ? 'block' : 'none';
      if (modalChkShowNumber) modalChkShowNumber.checked = state.showNumber;
      if (modalNumberWrap) modalNumberWrap.style.display = state.showNumber ? 'block' : 'none';
      if (modalInputNumberTpl) modalInputNumberTpl.value = state.numberTpl;
      if (modalChkShowQr) modalChkShowQr.checked = state.showQr;
      if (modalQrWrap) modalQrWrap.style.display = state.showQr ? 'block' : 'none';

      document.querySelectorAll('.cert-badge-name-x').forEach((el) => { el.textContent = `${state.nameX}%`; });
      document.querySelectorAll('.cert-badge-name-y').forEach((el) => { el.textContent = `${state.nameY}px`; });
      document.querySelectorAll('.cert-badge-name-xy').forEach((el) => { el.textContent = `${state.nameX}% · ${state.nameY}px`; });

      document.querySelectorAll('.cert-badge-nim-x').forEach((el) => { el.textContent = `${state.nimX}%`; });
      document.querySelectorAll('.cert-badge-nim-y').forEach((el) => { el.textContent = `${state.nimY}px`; });
      document.querySelectorAll('.cert-badge-nim-xy').forEach((el) => { el.textContent = `${state.nimX}% · ${state.nimY}px`; });

      document.querySelectorAll('.cert-badge-number-x').forEach((el) => { el.textContent = `${state.numberX}%`; });
      document.querySelectorAll('.cert-badge-number-y').forEach((el) => { el.textContent = `${state.numberY}px`; });
      document.querySelectorAll('.cert-badge-number-xy').forEach((el) => { el.textContent = `${state.numberX}% · ${state.numberY}px`; });

      document.querySelectorAll('.cert-badge-qr-x').forEach((el) => { el.textContent = `${state.qrX}%`; });
      document.querySelectorAll('.cert-badge-qr-y').forEach((el) => { el.textContent = `${state.qrY}px`; });
      document.querySelectorAll('.cert-badge-qr-xy').forEach((el) => { el.textContent = `${state.qrX}% · ${state.qrY}px`; });

      const now = new Date();
      const formattedNum = state.numberTpl
        .replace(/\{num:03d\}/g, '001')
        .replace(/\{num:04d\}/g, '0001')
        .replace(/\{num\}/g, '1')
        .replace(/\{year\}/g, String(now.getFullYear()))
        .replace(/\{month\}/g, String(now.getMonth() + 1).padStart(2, '0'))
        .replace(/\{day\}/g, String(now.getDate()).padStart(2, '0'))
        .replace(/\{nim\}/g, 'L200210001');
      document.querySelectorAll('.cert-val-number').forEach((el) => { el.textContent = formattedNum; });

      if (btnPreviewRealPdf) {
        const baseUrl = btnPreviewRealPdf.getAttribute('data-base-url') || '';
        if (baseUrl) {
          const qs = new URLSearchParams({
            name_x: state.nameX,
            name_y: state.nameY,
            nim_x: state.nimX,
            nim_y: state.nimY,
            number_x: state.numberX,
            number_y: state.numberY,
            font_size: state.fontSize,
            color: state.color,
            font_family: currentFontFamily,
            show_nim: state.showNim ? '1' : '0',
            show_number: state.showNumber ? '1' : '0',
            number_tpl: state.numberTpl,
            show_qr: state.showQr ? '1' : '0',
            qr_x: state.qrX,
            qr_y: state.qrY,
          });
          btnPreviewRealPdf.setAttribute('href', `${baseUrl}?${qs.toString()}`);
        }
      }

      applyCanvasLayer(inlineImg, inlineElName, inlineElNim, inlineElNumber, inlineElQr, state, 11);
      applyCanvasLayer(getModalCanvasEl(), modalElName, modalElNim, modalElNumber, modalElQr, state, 15);
    }

    function updateDimensions() {
      const hasImg = hasLoadedImage(modalImg) || hasLoadedImage(inlineImg);
      if (modalImg) modalImg.style.display = hasImg ? 'block' : 'none';
      if (modalBlankSheet) modalBlankSheet.style.display = hasImg ? 'none' : 'flex';

      const targetImg = hasLoadedImage(modalImg) ? modalImg : (hasLoadedImage(inlineImg) ? inlineImg : null);
      if (targetImg) {
        naturalWidth = targetImg.naturalWidth;
        naturalHeight = targetImg.naturalHeight;

        document.querySelectorAll('.cert-nat-res-txt').forEach((el) => {
          el.textContent = `${naturalWidth} × ${naturalHeight} px`;
        });
      } else {
        naturalWidth = 1920;
        naturalHeight = 1080;
        document.querySelectorAll('.cert-nat-res-txt').forEach((el) => {
          el.textContent = '1920 × 1080 px (Kanvas 16:9)';
        });
      }
      [sliderNameY, sliderNimY, sliderNumberY, sliderQrY].forEach((slider) => {
        if (slider) slider.max = naturalHeight;
      });
      syncAll();
    }

    [inlineImg, modalImg].forEach((imgEl) => {
      if (!imgEl) return;
      if (imgEl.complete && imgEl.src && !imgEl.src.endsWith('/')) {
        updateDimensions();
      } else {
        imgEl.onload = updateDimensions;
      }
    });

    function openModal() {
      modal.style.display = 'flex';
      document.body.style.overflow = 'hidden';
      setTimeout(updateDimensions, 80);
      setTimeout(updateDimensions, 320);
    }

    function closeModal() {
      modal.style.display = 'none';
      document.body.style.overflow = '';
      syncAll();
    }

    btnOpenModal?.addEventListener('click', openModal);
    btnOpenText?.addEventListener('click', openModal);
    inlineStage?.addEventListener('click', (e) => {
      if (e.target === inlineStage || e.target === inlineImg) openModal();
    });
    btnCloseX?.addEventListener('click', closeModal);
    btnCloseApply?.addEventListener('click', closeModal);

    window.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && modal.style.display === 'flex') closeModal();
    });

    inputImg?.addEventListener('change', (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = (evt) => {
        if (inlineImg) inlineImg.src = evt.target.result;
        if (modalImg) modalImg.src = evt.target.result;
        if (inlineStage) inlineStage.style.display = 'block';
        if (emptyMsg) emptyMsg.style.display = 'none';

        const parentRow = inputImg.closest('.form-row') || inputImg.closest('div[class*="field-"]');
        const topThumb = parentRow?.querySelector('img');
        if (topThumb && topThumb !== inlineImg && topThumb !== modalImg) {
          topThumb.src = evt.target.result;
        }
        updateDimensions();
      };
      reader.readAsDataURL(file);
    });

    function setupDraggable(element, getImg, inputXField, inputYField) {
      if (!element) return;
      let isDragging = false;
      let startX = 0;
      let startY = 0;
      let initialLeftPx = 0;
      let initialTopPx = 0;

      element.addEventListener('pointerdown', (e) => {
        const img = getImg();
        const renderedW = img?.clientWidth || 600;
        isDragging = true;
        startX = e.clientX;
        startY = e.clientY;
        const parsedLeft = parseFloat(element.style.left);
        const parsedTop = parseFloat(element.style.top);
        initialLeftPx = ((Number.isFinite(parsedLeft) ? parsedLeft : 50) / 100) * renderedW;
        initialTopPx = Number.isFinite(parsedTop) ? parsedTop : 0;
        element.setPointerCapture(e.pointerId);
        element.style.cursor = 'grabbing';
        e.preventDefault();
        e.stopPropagation();
      });

      element.addEventListener('pointermove', (e) => {
        if (!isDragging) return;
        const img = getImg();
        const renderedW = img?.clientWidth || 600;
        const renderedH = img?.clientHeight || 400;

        const newLeftPx = clamp(initialLeftPx + (e.clientX - startX), 0, renderedW);
        const newLeftPct = Math.round((newLeftPx / renderedW) * 100);
        const newTopPx = clamp(initialTopPx + (e.clientY - startY), 0, renderedH);

        element.style.left = `${newLeftPct}%`;
        element.style.top = `${newTopPx}px`;

        const scale = renderedH / naturalHeight;
        if (inputXField) {
          inputXField.value = newLeftPct;
          inputXField.dispatchEvent(new Event('input', { bubbles: true }));
        }
        if (inputYField) {
          inputYField.value = Math.round(newTopPx / scale);
          inputYField.dispatchEvent(new Event('input', { bubbles: true }));
        }
        syncAll();
      });

      const stopDrag = (e) => {
        if (!isDragging) return;
        isDragging = false;
        element.style.cursor = 'grab';
        try { element.releasePointerCapture(e.pointerId); } catch {}
      };
      element.addEventListener('pointerup', stopDrag);
      element.addEventListener('pointercancel', stopDrag);
    }

    setupDraggable(inlineElNumber, () => inlineImg, inputNumberX, inputNumberY);
    setupDraggable(inlineElName, () => inlineImg, inputNameX, inputNameY);
    setupDraggable(inlineElNim, () => inlineImg, inputNimX, inputNimY);
    setupDraggable(inlineElQr, () => inlineImg, inputQrX, inputQrY);
    setupDraggable(modalElNumber, getModalCanvasEl, inputNumberX, inputNumberY);
    setupDraggable(modalElName, getModalCanvasEl, inputNameX, inputNameY);
    setupDraggable(modalElNim, getModalCanvasEl, inputNimX, inputNimY);
    setupDraggable(modalElQr, getModalCanvasEl, inputQrX, inputQrY);

    function bindTwoWay(controlEl, targetField, eventName = 'input', isCheckbox = false) {
      if (!controlEl) return;
      controlEl.addEventListener(eventName, (e) => {
        if (targetField) {
          if (isCheckbox) targetField.checked = e.target.checked;
          else targetField.value = e.target.value;
          targetField.dispatchEvent(new Event(eventName, { bubbles: true }));
        }
        syncAll();
      });
    }

    bindTwoWay(sliderNameX, inputNameX);
    bindTwoWay(sliderNameY, inputNameY);
    bindTwoWay(sliderNimX, inputNimX);
    bindTwoWay(sliderNimY, inputNimY);
    bindTwoWay(sliderNumberX, inputNumberX);
    bindTwoWay(sliderNumberY, inputNumberY);
    bindTwoWay(sliderFontSize, inputNameFontSize);
    bindTwoWay(pickerColor, inputNameColor);
    bindTwoWay(inputColorHex, inputNameColor);
    bindTwoWay(modalSelectFont, selectFontFamily, 'change');
    bindTwoWay(modalChkShowNim, inputShowNim, 'change', true);
    bindTwoWay(modalChkShowNumber, inputShowNumber, 'change', true);
    bindTwoWay(modalInputNumberTpl, inputNumberTemplate);
    bindTwoWay(modalChkShowQr, inputShowQr, 'change', true);
    bindTwoWay(sliderQrX, inputQrX);
    bindTwoWay(sliderQrY, inputQrY);

    btnAutoCenter?.addEventListener('click', () => {
      [inputNameX, inputNimX, inputNumberX].forEach((inp) => {
        if (!inp) return;
        inp.value = 50;
        inp.dispatchEvent(new Event('input', { bubbles: true }));
      });
      syncAll();
    });

    [inputNameX, inputNameY, inputNimX, inputNimY, inputNumberX, inputNumberY, inputQrX, inputQrY, inputNameFontSize, inputNameColor, selectFontFamily, inputShowNim, inputShowNumber, inputShowQr, inputNumberTemplate].forEach((inp) => {
      if (!inp) return;
      inp.addEventListener('input', syncAll);
      inp.addEventListener('change', syncAll);
    });

    window.addEventListener('resize', syncAll);
    setTimeout(updateDimensions, 300);
    setTimeout(updateDimensions, 1000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initStudio);
  } else {
    initStudio();
  }
})();
