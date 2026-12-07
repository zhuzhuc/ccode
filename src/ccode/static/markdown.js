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
    document.querySelectorAll('.msg-body .math-pending, .harness-answer .math-pending, .text .math-pending, .artifact-preview-content .math-pending, span.math-pending').forEach(node => {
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

  function inline(text, depth=0) {
    if(depth>5)return escape(text);
    const pattern=/`([^`\n]+)`|\[([^\]\n]+)\]\(([^\s)]+)\)|\*\*([^*]+)\*\*|__([^_]+)__|\*([^*\n]+)\*|~~([^~]+)~~/g;
    let html='',from=0,match;
    while((match=pattern.exec(text))){
      html+=escape(text.slice(from,match.index));
      if(match[1]!==undefined){const badge=fileBadge(match[1]);html+='<code'+(badge?' class="md-file-code"':'')+'>'+badge+escape(match[1])+'</code>';}
      else if(match[2]!==undefined){
        const url=match[3];
        html+=/^(https?:\/\/|mailto:|\/[^/]|#)/i.test(url)?'<a href="'+escape(url)+'" target="_blank" rel="noopener noreferrer">'+inline(match[2],depth+1)+'</a>':inline(match[2],depth+1);
      } else if(match[4]!==undefined||match[5]!==undefined)html+='<strong>'+inline(match[4]??match[5],depth+1)+'</strong>';
      else if(match[6]!==undefined)html+='<em>'+inline(match[6],depth+1)+'</em>';
      else html+='<del>'+inline(match[7],depth+1)+'</del>';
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

  // Single code-block renderer: shared markup guarantees one dedicated copy control.
  function codeBlock(language, code) {
    return '<div class="md-code"><div class="md-code-head"><span>' + escape(String(language || '').trim() || 'code') +
      '</span><button type="button" data-copy-code aria-label="复制代码">复制</button></div><pre><code>' +
      escape(code) + '</code></pre></div>';
  }

  function renderBlocks(normalized) {
    const math=protectMath(normalized);
    const lines=math.text.split('\n');
    let i=0,html='';
    const starts=n=>/^(\s*```|#{1,6}\s|\s*[-+*]\s|\s*\d+\.\s|>\s?|\s*(?:---+|\*\*\*+)\s*$)/.test(lines[n]||'')||divider(lines[n+1]);
    while(i<lines.length){
      const line=lines[i];
      if(!line.trim()){i++;continue;}
      const fence=line.match(/^\s*```([^`]*)$/);
      if(fence){
        const code=[];i++;while(i<lines.length&&!/^\s*```\s*$/.test(lines[i]))code.push(lines[i++]);if(i<lines.length)i++;
        html+=codeBlock(fence[1], code.join('\n'));continue;
      }
      const heading=line.match(/^(#{1,6})\s+(.+?)\s*#*$/);
      if(heading){const level=heading[1].length;html+='<h'+level+'>'+inline(heading[2])+'</h'+level+'>';i++;continue;}
      if(/^\s*(?:---+|\*\*\*+)\s*$/.test(line)){html+='<hr>';i++;continue;}
      if(divider(lines[i+1])){
        const headers=cells(line);i+=2;let rows='';
        while(i<lines.length&&lines[i].trim()&&lines[i].includes('|')){const row=cells(lines[i++]);rows+='<tr>'+headers.map((_,n)=>'<td>'+inline(row[n]||'')+'</td>').join('')+'</tr>';}
        html+='<div class="md-table-wrap"><table><thead><tr>'+headers.map(h=>'<th>'+inline(h)+'</th>').join('')+'</tr></thead><tbody>'+rows+'</tbody></table></div>';continue;
      }
      if(/^>\s?/.test(line)){const quote=[];while(i<lines.length&&/^>\s?/.test(lines[i]))quote.push(lines[i++].replace(/^>\s?/,''));html+='<blockquote>'+renderBlocks(quote.join('\n'))+'</blockquote>';continue;}
      const list=line.match(/^(\s*)([-+*]|\d+\.)\s+(.+)$/);
      if(list){
        const indent=list[1].length,ordered=/\d/.test(list[2]),tag=ordered?'ol':'ul';let items='';
        while(i<lines.length){
          const item=lines[i].match(/^(\s*)([-+*]|\d+\.)\s+(.+)$/);
          if(!item||item[1].length!==indent||/\d/.test(item[2])!==ordered)break;
          let body=inline(item[3]);i++;const nested=[];
          while(i<lines.length&&lines[i].trim()&&(lines[i].match(/^\s*/)[0].length>indent)){nested.push(lines[i++].slice(indent+2));}
          if(nested.length)body+=renderBlocks(nested.join('\n'));
          items+='<li>'+body+'</li>';
        }
        html+='<'+tag+'>'+items+'</'+tag+'>';continue;
      }
      const paragraph=[line];i++;
      while(i<lines.length&&lines[i].trim()&&!starts(i))paragraph.push(lines[i++]);
      html+='<p>'+inline(paragraph.join('\n')).replace(/ {2,}\n/g,'<br>')+'</p>';
    }
    return math.restore(html);
  }

  function render(input){
    const normalized=String(input??'').replace(/\r\n?/g,'\n');
    if(!normalized)return '';
    const cacheable = normalized.length <= 16384;
    const cacheKey = cacheable ? ((root.katex ? '1:' : '0:') + normalized) : '';
    if (cacheable && blockCache.has(cacheKey)) {
      const hit = blockCache.get(cacheKey);
      blockCache.delete(cacheKey);
      blockCache.set(cacheKey, hit);
      return hit;
    }
    const html = renderBlocks(normalized);
    if (cacheable) {
      if (blockCache.size >= BLOCK_CACHE_MAX) blockCache.delete(blockCache.keys().next().value);
      blockCache.set(cacheKey, html);
    }
    return html;
  }

  root.CCodeMarkdown={render,inline,codeBlock};
})(globalThis);
