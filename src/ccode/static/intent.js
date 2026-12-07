/* Conservative routing: descriptive words alone never launch a tool. */
(function (root) {
  function classifyMessage(message, fileKind) {
    const text = String(message || '').trim();
    if (/^(?:hello|hi|hey|你好|您好|嗨|哈喽|谢谢|感谢|thanks|thank you|你是谁|你能做什么)[!！。.?？\s]*$/i.test(text)) return { action: 'chat', useTools: false };
    const informational = /不要|不用|别(?:执行|扫描|运行)|先别|仅(?:解释|说明)|只(?:解释|说明)|解释|介绍|原理|是什么|如何|怎么|为什么|[?？]|\b(?:explain|describe|what|how|why|don't|do not|without running)\b/i.test(text);
    if (informational) return { action: 'chat', useTools: false };
    const clean = text.replace(/[。！!]+$/, '');
    if (/^(?:(?:请|帮我)\s*)?(?:开始扫描|扫描目标|扫描当前目标|扫描\s+https?:\/\/\S+|scan(?: the)? target|start scan|scan\s+https?:\/\/\S+)$/i.test(clean)) {
      return { action: 'scan', useTools: true };
    }
    if (fileKind && /^(?:请)?(?:分析|解析|查看|检查)(?:这个|此|当前|选中的)?(?:文件|文档|图片|图像)$|^analy[sz]e (?:this |the )?(?:file|document|image)$/i.test(clean)) {
      return { action: fileKind === 'image' ? 'image' : 'file', useTools: true };
    }
    if (fileKind && /^(?:提取字符串|列出字符串|extract strings)$/i.test(clean)) return { action: 'strings', useTools: true };
    if (fileKind === 'image' && /^(?:提取|解码|decode|extract)\s*LSB(?:数据)?$/i.test(clean)) return { action: 'lsb', useTools: true };
    return { action: 'chat', useTools: true };
  }
  root.CCodeIntent = { classifyMessage };
})(globalThis);
