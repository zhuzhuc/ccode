/* Escaped Markdown renderer for assistant text: blocks before inline markup. */
(function(root){
  const escape = root.CCodeUtils?.esc || (value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])));
  const MATH_CACHE_MAX = 256;
  const mathCache = new Map();
  const BLOCK_CACHE_MAX = 96;
  const blockCache = new Map();
  let katexLoading = null;

  function renderKatexCached(tex, display, rawWhole) {
    const key = `${display}:${tex}`;
    if (mathCache.has(key)) {
      const hit = mathCache.get(key);
      mathCache.delete(key);
      mathCache.set(key, hit);
      return hit;
    }
    try {
      const html = root.katex.renderToString(tex, {
        displayMode: display,
        throwOnError: true,
        trust: false,
        strict: 'ignore',
        maxExpand: 200,
        maxSize: 20,
        output: 'htmlAndMathml'
      });
      if (mathCache.size >= MATH_CACHE_MAX) {
        mathCache.delete(mathCache.keys().next().value);
      }
      mathCache.set(key, html);
      return html;
    } catch {
      return '<code class="math-error" title="公式格式有误">' + escape(rawWhole) + '</code>';
    }
  }

  function upgradePendingMath() {
    if (typeof document === 'undefined' || !root.katex) return;
    blockCache.clear();
    document.querySelectorAll('.msg-body .math-pending, .harness-answer .math-pending, .text .math-pending, .artifact-preview-content .math-pending, .cv-md-doc .math-pending, span.math-pending').forEach(node => {
      const tex = node.dataset.tex || '';
      const display = node.dataset.display === '1';
      const raw = node.textContent || tex;
      node.outerHTML = renderKatexCached(tex, display, raw);
    });
  }

  function ensureKatexLoaded() {
    if (root.katex || typeof document === 'undefined' || !document.head) return null;
    if (katexLoading) return katexLoading;
    katexLoading = new Promise(resolve => {
      if (!document.querySelector('link[data-katex-css], link[href*="katex.min.css"]')) {
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = '/static/vendor/katex/katex.min.css?katex=0.16';
        link.dataset.katexCss = '1';
        document.head.appendChild(link);
      }
      const existing = document.querySelector('script[data-katex-js], script[src*="katex.min.js"]');
      if (existing) {
        existing.addEventListener('load', () => { upgradePendingMath(); resolve(root.katex); }, { once: true });
        return;
      }
      const script = document.createElement('script');
      script.src = '/static/vendor/katex/katex.min.js?katex=0.16';
      script.async = true;
      script.dataset.katexJs = '1';
      script.onload = () => {
        upgradePendingMath();
        resolve(root.katex);
      };
      script.onerror = () => {
        katexLoading = null;
        resolve(null);
      };
      document.head.appendChild(script);
    });
    return katexLoading;
  }

  function fileBadge(raw) {
    const m = String(raw || '').trim().match(/^(?:[\w.~-]+\/)*[\w.-]+\.(m?js|cjs|tsx?|jsx|py|cpp|cc|cxx|c|hpp|h|java|css|html?|json|toml|ya?ml|md|sh|sql|go|rs|swift)$/i);
    if (!m) return '';
    const ext = m[1].toLowerCase();
    const map = {js:['js','JS'],mjs:['js','JS'],cjs:['js','JS'],jsx:['js','JSX'],ts:['ts','TS'],tsx:['ts','TSX'],py:['py','PY'],cpp:['ts','C++'],cc:['ts','C++'],cxx:['ts','C++'],hpp:['ts','C++'],c:['ts','C'],h:['ts','H'],java:['html','JV'],css:['css','{}'],html:['html','<>'],htm:['html','<>'],json:['cfg','{}'],toml:['cfg','⚙'],yaml:['cfg','⚙'],yml:['cfg','⚙'],md:['md','M↓'],sh:['sh','$'],sql:['sql','SQL'],go:['go','GO'],rs:['rs','RS'],swift:['swift','SW']};
    const [cls, label] = map[ext] || ['cfg', ext.toUpperCase()];
    return '<span class="md-file-badge ext-' + cls + '" aria-hidden="true">' + escape(label) + '</span>';
  }

  function slugifyHeading(raw) {
    return String(raw || '')
      .replace(/`([^`]+)`/g, '$1')
      .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
      .replace(/[*_~]+/g, '')
      .trim()
      .toLowerCase()
      .replace(/[^\p{L}\p{N}\s_-]+/gu, '')
      .replace(/\s+/g, '-')
      .replace(/-+/g, '-')
      .replace(/^-|-$/g, '') || 'section';
  }

  function inline(text, depth=0, opts=null) {
    if(depth>5)return escape(text);
    const pattern=/`([^`\n]+)`|\[!\[([^\]\n]*)\]\(([^\s)]+)\)\]\(([^\s)]+)\)|!\[([^\]\n]*)\]\(([^\s)]+)\)|\[([^\]\n]+)\]\(([^\s)]+)\)|\*\*([^*]+)\*\*|__([^_]+)__|\*([^*\n]+)\*|~~([^~]+)~~/g;
    let html='',from=0,match;
    while((match=pattern.exec(text))){
      html+=escape(text.slice(from,match.index));
      if(match[1]!==undefined){const badge=fileBadge(match[1]);html+='<code'+(badge?' class="md-file-code"':'')+'>'+badge+escape(match[1])+'</code>';}
      else if(match[2]!==undefined){
        const alt=match[2], imgUrl=match[3], href=match[4];
        const resolvedImg = typeof opts?.resolveImage === 'function' ? opts.resolveImage(imgUrl, alt) : null;
        const safeHref = /^(https?:\/\/|mailto:)/i.test(href) ? href : '';
        if (resolvedImg && /^(?:\/api\/|https?:\/\/)/i.test(resolvedImg)) {
          const imgHtml = '<img class="md-inline-img" src="'+escape(resolvedImg)+'" alt="'+escape(alt||'')+'" loading="lazy">';
          html += safeHref ? '<a class="md-badge-link" href="'+escape(safeHref)+'" target="_blank" rel="noopener noreferrer">'+imgHtml+'</a>' : imgHtml;
        } else {
          html += safeHref ? '<a href="'+escape(safeHref)+'" target="_blank" rel="noopener noreferrer">'+escape(alt||href)+'</a>' : escape(alt||href);
        }
      }
      else if(match[5]!==undefined){
        const alt=match[5], url=match[6];
        const resolvedImg = typeof opts?.resolveImage === 'function' ? opts.resolveImage(url, alt) : null;
        if (resolvedImg && /^(?:\/api\/|https?:\/\/)/i.test(resolvedImg)) {
          html+='<figure class="md-shot-card cv-md-figure"><img class="md-shot-img cv-md-img" src="'+escape(resolvedImg)+'" alt="'+escape(alt||'')+'" loading="lazy">'+(alt?'<figcaption class="md-shot-cap">'+escape(alt)+'</figcaption>':'')+'</figure>';
        } else if(/^\/api\/(?:computer\/screenshots\/[A-Za-z0-9_-]+|files\/[A-Za-z0-9_-]+\/image|file-raw\?[^\s"'<>]+)$/.test(url)){
          html+='<figure class="md-shot-card"><img class="md-shot-img" src="'+escape(url)+'" alt="'+escape(alt||'窗口截图')+'" loading="lazy">'+(alt?'<figcaption class="md-shot-cap">'+escape(alt)+'</figcaption>':'')+'</figure>';
        } else {
          html+=escape(alt||url);
        }
      } else if(match[7]!==undefined){
        const url=match[8];
        const linkInfo = typeof opts?.resolveLink === 'function' ? opts.resolveLink(url) : null;
        if (linkInfo?.anchor) {
          html+='<a href="#'+escape(linkInfo.anchor)+'" data-md-anchor="'+escape(linkInfo.anchor)+'">'+inline(match[7],depth+1,opts)+'</a>';
        } else if (linkInfo?.local) {
          html+='<a href="#" data-md-local-link="'+escape(linkInfo.local)+'">'+inline(match[7],depth+1,opts)+'</a>';
        } else if (linkInfo?.href && /^(https?:\/\/|mailto:)/i.test(linkInfo.href)) {
          html+='<a href="'+escape(linkInfo.href)+'" target="_blank" rel="noopener noreferrer">'+inline(match[7],depth+1,opts)+'</a>';
        } else {
          html+=/^(https?:\/\/|mailto:|\/[^/]|#)/i.test(url)?'<a href="'+escape(url)+'" target="_blank" rel="noopener noreferrer">'+inline(match[7],depth+1,opts)+'</a>':inline(match[7],depth+1,opts);
        }
      } else if(match[9]!==undefined||match[10]!==undefined)html+='<strong>'+inline(match[9]??match[10],depth+1,opts)+'</strong>';
      else if(match[11]!==undefined)html+='<em>'+inline(match[11],depth+1,opts)+'</em>';
      else html+='<del>'+inline(match[12],depth+1,opts)+'</del>';
      from=pattern.lastIndex;
    }
    return html+escape(text.slice(from));
  }

  const cells=line=>line.trim().replace(/^\|/,'').replace(/\|$/,'').split('|').map(s=>s.trim());
  const divider=line=>/^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line||'');

  function protectMath(input) {
    if (!input.includes('$') && !input.includes('\\(') && !input.includes('\\[')) {
      return { text: input, restore: html => html };
    }
    const formulas=[];
    let prefix='\uE000MATH';while(input.includes(prefix))prefix+='X';
    // Protect code before formulas, and formulas before Markdown emphasis and
    // tables, so underscores, pipes and newlines keep their TeX meaning.
    const pattern=/^(`{3,})[^\n]*\n[\s\S]*?^\1\s*$|`[^`\n]*`|(\\{1,2})\[([\s\S]*?)\2\]|(\\{1,2})\(([\s\S]*?)\4\)|\$\$([\s\S]*?)\$\$|(?<![\\$\d])\$(?!\s|\d+\s*(?:[,.;!?]|$))([^$\n]+?)\$(?!\d)/gm;
    const canLazyLoad = typeof document !== 'undefined' && !!document.head;
    const text=input.replace(pattern,(whole,fence,displaySlash,displayBody,inlineSlash,inlineBody,dollars,inlineDollar)=>{
      if(fence || whole.startsWith('`'))return whole;
      if(!root.katex && !canLazyLoad)return whole;
      const display=displayBody!==undefined || dollars!==undefined;
      let tex=displayBody ?? inlineBody ?? dollars ?? inlineDollar;
      if((displaySlash || inlineSlash)?.length===2)tex=tex.replace(/\\\\(?=[a-zA-Z])/g,'\\');
      tex=tex.replace(/\\_(?=\{|[a-zA-Z0-9])/g,'_');
      let html;
      if (root.katex) {
        html = renderKatexCached(tex, display, whole);
      } else {
        ensureKatexLoaded();
        html = '<span class="math-pending" data-display="' + (display ? '1' : '0') + '" data-tex="' + escape(tex) + '">' + escape(whole) + '</span>';
      }
      const token=prefix+formulas.length+'\uE001';formulas.push(html);return token;
    });
    if (!formulas.length) return { text, restore: html => html };
    return {text,restore:html=>html.replace(new RegExp(prefix+'(\\d+)\uE001','g'),(_,n)=>formulas[Number(n)])};
  }

  const SHELL_LANGS = new Set(['powershell', 'ps1', 'pwsh', 'cmd', 'bat', 'dos', 'bash', 'sh', 'shell', 'zsh']);
  const LONG_CODE_LINES = 24;

  const SYNTAX_KW = {
    py: new Set(['def','class','return','if','elif','else','for','while','try','except','finally','with','as','import','from','pass','break','continue','yield','async','await','lambda','raise','in','not','and','or','is','None','True','False','self','global','nonlocal']),
    js: new Set(['function','const','let','var','return','if','else','for','while','do','switch','case','default','try','catch','finally','throw','new','class','extends','import','export','from','async','await','yield','typeof','instanceof','in','of','null','undefined','true','false','this','super','interface','type','enum','implements','public','private','readonly']),
    rs: new Set(['fn','let','mut','pub','struct','enum','impl','trait','for','in','while','loop','if','else','match','return','use','mod','crate','super','self','Self','where','async','await','move','unsafe','const','static','type','ref','as','true','false','Some','None','Ok','Err']),
    ps: new Set(['function','param','return','if','elseif','else','foreach','for','while','switch','try','catch','finally','throw','in','true','false','null','begin','process','end','filter','select','where']),
    sh: new Set(['if','then','else','elif','fi','for','in','do','done','while','case','esac','function','return','local','export','set','unset','echo','exit','true','false']),
    sql: new Set(['select','from','where','join','left','right','inner','outer','on','group','by','order','limit','offset','insert','into','values','update','update','set','delete','create','table','index','if','not','exists','primary','key','and','or','as','distinct','count','sum','avg','max','min','null','asc','desc','having','union','all']),
    clike: new Set(['int','long','float','double','char','void','bool','auto','const','static','struct','class','enum','public','private','protected','virtual','override','return','if','else','for','while','switch','case','break','continue','namespace','using','template','typename','new','delete','nullptr','true','false','func','package','defer','go','chan','range','var','type','interface','map','string']),
    json: new Set(['true','false','null']),
  };

  function syntaxFamily(lang) {
    const l = String(lang || '').toLowerCase();
    if (l === 'python' || l === 'py') return 'py';
    if (['js','javascript','mjs','cjs','ts','typescript','jsx','tsx'].includes(l)) return 'js';
    if (l === 'rust' || l === 'rs') return 'rs';
    if (['powershell','ps1','pwsh'].includes(l)) return 'ps';
    if (['bash','sh','shell','zsh','cmd','bat','dos'].includes(l)) return 'sh';
    if (l === 'sql' || l === 'sqlite' || l === 'postgres') return 'sql';
    if (['c','cpp','c++','cc','h','hpp','java','go','golang','cs','csharp'].includes(l)) return 'clike';
    if (l === 'json' || l === 'jsonc') return 'json';
    if (['yaml','yml','toml','ini'].includes(l)) return 'cfg';
    if (['css','scss'].includes(l)) return 'css';
    if (['html','xml','svg'].includes(l)) return 'html';
    if (['diff','patch'].includes(l)) return 'diff';
    return '';
  }

  function highlightLine(line, family) {
    if (!line || !family) return escape(line);
    const kw = SYNTAX_KW[family] || null;
    const isHashCom = family === 'py' || family === 'sh' || family === 'ps' || family === 'cfg';
    const isSlashCom = family === 'js' || family === 'rs' || family === 'clike' || family === 'css' || family === 'json';
    const isDashCom = family === 'sql';
    const re = /("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|\/\/.*$|#.*$|--\s.*$|\/\*.*?\*\/|\$[A-Za-z_][\w.:]*|\b0x[0-9a-fA-F]+\b|\b\d+(?:\.\d+)?\b|-[A-Za-z][A-Za-z0-9-]*|\b[A-Za-z_][A-Za-z0-9_]*\b(?=\s*\()|\b[A-Za-z_][A-Za-z0-9_-]*\b)/g;
    let out = '', last = 0, m;
    while ((m = re.exec(line))) {
      if (m.index > last) out += escape(line.slice(last, m.index));
      const tok = m[0];
      let cls = '';
      if ((tok.startsWith('//') && isSlashCom) || (tok.startsWith('#') && isHashCom) || (tok.startsWith('--') && isDashCom) || tok.startsWith('/*')) {
        cls = 'tok-com';
      } else if (tok.startsWith('"') || tok.startsWith("'") || tok.startsWith('`')) {
        if (family === 'json' && /^\s*:/.test(line.slice(re.lastIndex))) cls = 'tok-attr';
        else cls = 'tok-str';
      } else if (tok.startsWith('$') && (family === 'ps' || family === 'sh')) {
        cls = 'tok-var';
      } else if (/^(?:0x[0-9a-fA-F]+|\d)/.test(tok)) {
        cls = 'tok-num';
      } else if (tok.startsWith('-') && (family === 'ps' || family === 'sh')) {
        cls = 'tok-attr';
      } else if (family === 'ps' && /^[A-Z][a-z]+-[A-Z][A-Za-z0-9]+$/.test(tok)) {
        cls = 'tok-fn';
      } else if (family === 'cfg' && /^\s*[:=]/.test(line.slice(re.lastIndex))) {
        cls = 'tok-attr';
      } else if (kw && kw.has(family === 'sql' || family === 'ps' ? tok.toLowerCase() : tok)) {
        cls = 'tok-kw';
      } else if (/^\s*\(/.test(line.slice(re.lastIndex)) && /^[A-Za-z_]/.test(tok)) {
        cls = 'tok-fn';
      } else if (/^[A-Z][A-Za-z0-9_]+$/.test(tok) && (family === 'py' || family === 'js' || family === 'rs' || family === 'clike')) {
        cls = 'tok-type';
      }
      out += cls ? '<span class="' + cls + '">' + escape(tok) + '</span>' : escape(tok);
      last = re.lastIndex;
    }
    if (last < line.length) out += escape(line.slice(last));
    return out;
  }

  function highlightHtmlLine(line) {
    const re = /(<!--[\s\S]*?-->|<\/?[a-zA-Z][\w:-]*|\/?>|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b[a-zA-Z_:][\w:.-]*(?=\s*=))/g;
    let out = '', last = 0, m;
    while ((m = re.exec(line))) {
      if (m.index > last) out += escape(line.slice(last, m.index));
      const tok = m[0];
      const cls = tok.startsWith('<!--') ? 'tok-com'
        : (tok.startsWith('<') || tok === '>' || tok === '/>') ? 'tok-kw'
        : (tok.startsWith('"') || tok.startsWith("'")) ? 'tok-str'
        : 'tok-attr';
      out += '<span class="' + cls + '">' + escape(tok) + '</span>';
      last = re.lastIndex;
    }
    if (last < line.length) out += escape(line.slice(last));
    return out;
  }

  function diffLineClass(line) {
    if (/^(?:diff --git|index [0-9a-f]|--- |\+\+\+ )/.test(line)) return 'tok-diff-hdr';
    if (line.startsWith('@@')) return 'tok-diff-hunk';
    if (line.startsWith('+')) return 'tok-diff-add';
    if (line.startsWith('-')) return 'tok-diff-del';
    return '';
  }

  function renderHighlightedCode(body, langRaw) {
    const lines = body ? body.split('\n') : [''];
    const family = syntaxFamily(langRaw);
    const canHighlight = Boolean(family) && lines.length <= 400 && body.length <= 45000;
    if (family === 'diff' && canHighlight) {
      return lines.map(ln => {
        const cls = diffLineClass(ln);
        return '<span class="md-cl' + (cls ? ' ' + cls : '') + '">' + escape(ln) + '</span>';
      }).join('\n');
    }
    const renderLine = (ln) => !canHighlight ? escape(ln)
      : (family === 'html' ? highlightHtmlLine(ln) : highlightLine(ln, family));
    if (lines.length <= 1) return renderLine(body);
    return lines.map(ln => '<span class="md-cl">' + renderLine(ln) + '</span>').join('\n');
  }

  function safeSvgDataUri(rawSvg) {
    const trimmed = String(rawSvg || '').trim();
    if (!/^<svg\b[\s\S]*<\/svg>\s*$/i.test(trimmed) || trimmed.length > 60000) return '';
    // Defense-in-depth: strip scripts, event handlers, foreignObject, and javascript: URIs
    // even though <img>-embedded SVGs are already sandboxed by the browser.
    let clean = trimmed
      .replace(/<script\b[\s\S]*?<\/script>/gi, '')
      .replace(/<foreignObject\b[\s\S]*?<\/foreignObject>/gi, '')
      .replace(/\son[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, '')
      .replace(/javascript\s*:/gi, '');
    if (!/\bxmlns\s*=/i.test(clean)) {
      clean = clean.replace(/^<svg\b/i, '<svg xmlns="http://www.w3.org/2000/svg"');
    }
    try {
      return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(clean);
    } catch {
      return '';
    }
  }

  // Single code-block renderer: shared markup guarantees one dedicated copy control,
  // syntax highlighting, pure-CSS line numbers, run-in-terminal for shell blocks,
  // safe sandboxed SVG preview, and fold/word-wrap controls for long blocks.
  function codeBlock(language, code) {
    const info = String(language || '').trim();
    const file = info.match(/^(\S+)\s+(?:(?:file|path|title)=)?["']?([^"']+\.\w+)["']?$/i);
    const langRaw = file ? file[1] : info;
    const fileTag = file ? '<span class="s7-code-path">' + escape(file[2]) + '</span>' : '';
    const langLow = langRaw.toLowerCase();
    const body = String(code || '');
    const lines = body ? body.split('\n') : [];
    const lineCount = lines.length;
    const isLong = lineCount >= LONG_CODE_LINES;
    const isDiff = langLow === 'diff' || langLow === 'patch';
    const defaultLinenos = !isDiff && lineCount >= 6;
    const svgUri = (langLow === 'svg' || ((langLow === 'xml' || langLow === 'html') && /^\s*<svg\b/i.test(body)))
      ? safeSvgDataUri(body)
      : '';
    const svgPreview = svgUri
      ? '<div class="md-svg-preview" data-sidebar-code data-lang="svg" title="点击在右侧栏预览与缩放"><img class="md-svg-img" src="' + svgUri + '" alt="SVG 预览" loading="lazy"><span class="md-svg-open-hint">右侧栏查看</span></div>'
      : '';
    const sidebarKinds = new Set(['svg', 'html', 'htm', 'xml', 'markdown', 'md', 'css', 'scss', 'js', 'javascript', 'ts', 'typescript', 'jsx', 'tsx', 'py', 'python', 'json', 'yaml', 'yml', 'toml', 'sql', 'go', 'rs', 'rust', 'c', 'cpp', 'java', 'sh', 'bash', 'ps1', 'powershell']);
    const sidebarBtn = (svgUri || sidebarKinds.has(langLow) || lineCount >= 3)
      ? '<button type="button" data-sidebar-code data-lang="' + escape(svgUri ? 'svg' : (langLow || 'text')) + '" title="在右侧栏中预览与下载" aria-label="在右侧栏查看">右侧查看</button>'
      : '';
    const runBtn = SHELL_LANGS.has(langLow)
      ? '<button type="button" data-run-code data-lang="' + escape(langLow) + '" title="填入内嵌终端，按 Enter 执行" aria-label="发送到终端">终端运行</button>'
      : '';
    const lineNoBtn = lineCount >= 3
      ? '<button type="button" data-linenos-code class="' + (defaultLinenos ? 'is-on' : '') + '" aria-pressed="' + String(defaultLinenos) + '" title="切换行号">行号</button>'
      : '';
    const wrapBtn = '<button type="button" data-wrap-code aria-pressed="false" title="切换自动换行">换行</button>';
    const foldBtn = isLong
      ? '<button type="button" data-fold-code aria-expanded="false" title="展开或折叠长代码块">展开</button>'
      : '';
    const lineBadge = lineCount >= 8
      ? '<span class="md-code-lines">' + lineCount + ' 行</span>'
      : '';
    const foldBar = isLong
      ? '<button type="button" class="md-code-expand-bar" data-fold-code>展开完整代码（共 ' + lineCount + ' 行）</button>'
      : '';
    const cls = ['md-code', isLong ? 'is-long-code is-code-collapsed' : '', defaultLinenos ? 'has-linenos' : '', svgUri ? 'has-svg-preview' : ''].filter(Boolean).join(' ');
    return '<div class="' + cls + '" data-lines="' + lineCount + '" data-lang="' + escape(svgUri ? 'svg' : (langLow || 'text')) + '"><div class="md-code-head"><span class="md-code-lang">' +
      escape(svgUri ? 'svg' : (langRaw || 'code')) + fileTag + lineBadge + '</span><span class="md-code-actions">' + sidebarBtn + runBtn + lineNoBtn + wrapBtn + foldBtn +
      '<button type="button" data-copy-code aria-label="复制代码">复制</button></span></div>' + svgPreview + '<pre><code>' +
      renderHighlightedCode(body, langRaw) + '</code></pre>' + foldBar + '</div>';
  }

  function renderBlocks(normalized, opts=null, slugCounts=null) {
    const math=protectMath(normalized);
    const lines=math.text.split('\n');
    const seenSlugs = slugCounts || (opts?.headingIds ? Object.create(null) : null);
    let i=0,html='';
    const starts=n=>/^(\s*```|\s*<svg\b|#{1,6}\s|\s*[-+*]\s|\s*\d+\.\s|>\s?|\s*(?:---+|\*\*\*+)\s*$)/i.test(lines[n]||'')||divider(lines[n+1]);
    while(i<lines.length){
      const line=lines[i];
      if(!line.trim()){i++;continue;}
      const fence=line.match(/^\s*```([^`]*)$/);
      if(fence){
        const code=[];i++;while(i<lines.length&&!/^\s*```\s*$/.test(lines[i]))code.push(lines[i++]);if(i<lines.length)i++;
        html+=codeBlock(fence[1], code.join('\n'));continue;
      }
      if(/^\s*<svg\b/i.test(line)){
        let endIdx=-1;
        for(let j=i;j<lines.length;j++){
          if(/<\/svg>/i.test(lines[j])){endIdx=j;break;}
        }
        if(endIdx>=i){
          const svgBlock=lines.slice(i,endIdx+1).join('\n');
          const closeMatch=svgBlock.match(/^([\s\S]*?<\/svg>)([\s\S]*)$/i);
          if(closeMatch){
            html+=codeBlock('svg', closeMatch[1].trim());
            const trailing=closeMatch[2].trim();
            if(trailing)html+='<p>'+inline(trailing,0,opts)+'</p>';
            i=endIdx+1;continue;
          }
        }
      }
      const heading=line.match(/^(#{1,6})\s+(.+?)\s*#*$/);
      if(heading){
        const level=heading[1].length;
        let hAttr='';
        if (seenSlugs) {
          const base = slugifyHeading(heading[2]);
          const count = (seenSlugs[base] || 0) + 1;
          seenSlugs[base] = count;
          const slug = count > 1 ? `${base}-${count}` : base;
          hAttr = ' data-md-heading="' + escape(slug) + '"';
        }
        html+='<h'+level+hAttr+'>'+inline(heading[2],0,opts)+'</h'+level+'>';i++;continue;
      }
      if(/^\s*(?:---+|\*\*\*+)\s*$/.test(line)){html+='<hr>';i++;continue;}
      if(divider(lines[i+1])){
        const headers=cells(line);i+=2;let rows='';
        while(i<lines.length&&lines[i].trim()&&lines[i].includes('|')){const row=cells(lines[i++]);rows+='<tr>'+headers.map((_,n)=>'<td>'+inline(row[n]||'',0,opts)+'</td>').join('')+'</tr>';}
        html+='<div class="md-table-wrap"><div class="md-table-tools"><button type="button" data-copy-table="tsv" title="复制为制表符表格（可直接粘贴到 Excel）">复制表格</button><button type="button" data-copy-table="md" title="复制为 Markdown 表格">复制 MD</button></div><table><thead><tr>'+headers.map(h=>'<th>'+inline(h,0,opts)+'</th>').join('')+'</tr></thead><tbody>'+rows+'</tbody></table></div>';continue;
      }
      if(/^>\s?/.test(line)){
        const quote=[];while(i<lines.length&&/^>\s?/.test(lines[i]))quote.push(lines[i++].replace(/^>\s?/,''));
        const calloutMatch=(quote[0]||'').trim().match(/^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)$/i);
        if(calloutMatch){
          const kind=calloutMatch[1].toLowerCase();
          const meta={
            note:{label:'备注',ico:'<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>'},
            tip:{label:'提示',ico:'<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18h6"/><path d="M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2Z"/></svg>'},
            important:{label:'重要',ico:'<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><line x1="12" y1="7" x2="12" y2="11"/><line x1="12" y1="14" x2="12.01" y2="14"/></svg>'},
            warning:{label:'注意',ico:'<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>'},
            caution:{label:'警告',ico:'<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="7.86 2 16.14 2 22 7.86 22 16.14 16.14 22 7.86 22 2 16.14 2 7.86 7.86 2"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>'},
          }[kind];
          const titleHtml=calloutMatch[2]?meta.label+' · '+inline(calloutMatch[2],0,opts):meta.label;
          const bodyLines=quote.slice(1);
          const bodyHtml=bodyLines.length?'<div class="md-callout-body">'+renderBlocks(bodyLines.join('\n'),opts,seenSlugs)+'</div>':'';
          html+='<div class="md-callout is-'+kind+'"><div class="md-callout-head"><span class="md-callout-ico" aria-hidden="true">'+meta.ico+'</span><span class="md-callout-title">'+titleHtml+'</span></div>'+bodyHtml+'</div>';
          continue;
        }
        html+='<blockquote>'+renderBlocks(quote.join('\n'),opts,seenSlugs)+'</blockquote>';continue;
      }
      const list=line.match(/^(\s*)([-+*]|\d+\.)\s+(.+)$/);
      if(list){
        const indent=list[1].length,ordered=/\d/.test(list[2]),tag=ordered?'ol':'ul';
        const startNum=ordered?parseInt(list[2],10):1;
        let items='',hasTask=false;
        while(i<lines.length){
          let peek=i;
          while(peek<lines.length&&!lines[peek].trim())peek++;
          const item=(lines[peek]||'').match(/^(\s*)([-+*]|\d+\.)\s+(.+)$/);
          if(!item||item[1].length!==indent||/\d/.test(item[2])!==ordered)break;
          i=peek;
          const taskMatch=!ordered?item[3].match(/^\[([ xX])\]\s+(.+)$/):null;
          let body=taskMatch?inline(taskMatch[2],0,opts):inline(item[3],0,opts);
          i++;const nested=[];
          while(i<lines.length){
            if(!lines[i].trim()){
              let np=i+1;
              while(np<lines.length&&!lines[np].trim())np++;
              if(np<lines.length&&(lines[np].match(/^\s*/)[0].length>indent)){
                nested.push('');
                i++;
                continue;
              }
              break;
            }
            if(lines[i].match(/^\s*/)[0].length>indent){
              nested.push(lines[i++].slice(indent+2));
            }else{
              break;
            }
          }
          if(nested.length)body+=renderBlocks(nested.join('\n'),opts,seenSlugs);
          if(taskMatch){
            hasTask=true;
            const checked=taskMatch[1].toLowerCase()==='x';
            items+='<li class="md-task '+(checked?'is-checked':'is-unchecked')+'"><span class="md-task-box" aria-hidden="true">'+(checked?'✓':'')+'</span><span class="md-task-body">'+body+'</span></li>';
          }else{
            items+='<li>'+body+'</li>';
          }
        }
        const attrs=(ordered&&startNum>1?' start="'+startNum+'"':'')+(hasTask?' class="md-task-list"':'');
        html+='<'+tag+attrs+'>'+items+'</'+tag+'>';continue;
      }
      const paragraph=[line];i++;
      while(i<lines.length&&lines[i].trim()&&!starts(i))paragraph.push(lines[i++]);
      html+='<p>'+inline(paragraph.join('\n'),0,opts).replace(/ {2,}\n/g,'<br>')+'</p>';
    }
    return math.restore(html);
  }

  function render(input, opts=null){
    const normalized=String(input??'').replace(/\r\n?/g,'\n');
    if(!normalized)return '';
    const cacheable = !opts && normalized.length <= 16384;
    const cacheKey = cacheable ? ((root.katex ? '1:' : '0:') + normalized) : '';
    if (cacheable && blockCache.has(cacheKey)) {
      const hit = blockCache.get(cacheKey);
      blockCache.delete(cacheKey);
      blockCache.set(cacheKey, hit);
      return hit;
    }
    const html = renderBlocks(normalized, opts);
    if (cacheable) {
      if (blockCache.size >= BLOCK_CACHE_MAX) blockCache.delete(blockCache.keys().next().value);
      blockCache.set(cacheKey, html);
    }
    return html;
  }

  root.CCodeMarkdown={render,inline,codeBlock,safeSvgDataUri,slugifyHeading};
})(globalThis);
