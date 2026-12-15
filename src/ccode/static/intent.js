/* Action-first routing: explicit prohibitions & pure conceptual chat stay tool-free; tasks & local checks use tools. */
(function (root) {
  function classifyMessage(message, fileKind) {
    const text = String(message || '').trim();
    if (/^(?:hello|hi|hey|你好|您好|嗨|哈喽|谢谢|感谢|thanks|thank you|你是谁|你能做什么)[!！。.?？\s]*$/i.test(text)) return { action: 'chat', useTools: false };
    const explicitNoTools = /不要|不用|别(?:执行|扫描|运行|查|读|改|删|动)|先别|仅(?:解释|说明)|只(?:解释|说明)|\b(?:don't|do not|without running)\b/i.test(text);
    if (explicitNoTools) return { action: 'chat', useTools: false };
    if (!fileKind && /^(?:@computer\b|@电脑操控|(?:please )?(?:describe|read|inspect|look at) (?:the |my )?(?:current )?(?:screen|window)\b)/i.test(text)) {
      return { action: 'chat', useTools: true };
    }
    const clean = text.replace(/[。！!]+$/, '');
    if (/^(?:(?:请|帮我)\s*)?(?:开始扫描|扫描目标|扫描当前目标|扫描\s+https?:\/\/\S+|scan(?: the)? target|start scan|scan\s+https?:\/\/\S+)$/i.test(clean)) {
      return { action: 'scan', useTools: true };
    }
    if (fileKind && /^(?:请)?(?:分析|解析|查看|检查)(?:这个|此|当前|选中的)?(?:文件|文档|图片|图像)$|^analy[sz]e (?:this |the )?(?:file|document|image)$/i.test(clean)) {
      return { action: fileKind === 'image' ? 'image' : 'file', useTools: true };
    }
    if (fileKind && /^(?:提取字符串|列出字符串|extract strings)$/i.test(clean)) return { action: 'strings', useTools: true };
    if (fileKind === 'image' && /^(?:提取|解码|decode|extract)\s*LSB(?:数据)?$/i.test(clean)) return { action: 'lsb', useTools: true };
    const liveLocalQuery =
      /(?:我的?|本机|这台|当前)(?:的)?(?:电脑|机器|主机|设备|系统|显卡|显存|处理器|内存|硬盘|磁盘|配置|硬件|目录|文件夹|桌面|下载|文档|进程|端口|网络|窗口|剪贴板|项目|仓库|环境|版本)|(?:电脑|本机|机器|主机|系统|硬件)(?:的)?(?:配置|参数|规格|型号|信息|状态)|(?:显卡|显存|处理器|CPU|GPU|RAM|VRAM|主板|硬盘|磁盘|内存|端口|进程).{0,8}(?:是什么|型号|多少|多大|占用|情况|列表|有哪些|哪个|被谁)|(?:桌面|下载|文档|主目录|当前目录|文件夹).{0,6}(?:有|有哪些|什么|列出|列表)|\b(?:my|this)\s+(?:pc|computer|mac|machine|laptop|system|os|cpu|gpu|ram|vram|disk|storage|hardware|specs?|desktop|files?|folder|directory|ports?|process(?:es)?|env(?:ironment)?)\b|\b(?:system\s+info|hardware\s+(?:info|specs?)|host\s+info|listening\s+ports?|running\s+process(?:es)?)\b/i.test(text);
    const delegatedAction =
      /帮我|替我|给我(?:查|找|看|建|写|改|删|装|开|关|测|跑|拉|推|清|打|发|做)|请(?:你)?(?:帮|执行|运行|查|看|读|写|改|修|删|建|创建|新建|打开|关闭|关掉|重启|启动|停止|结束|杀|装|安装|卸载|清理|整理|压缩|解压|下载|上传|复制|移动|重命名|置顶|最小化|最大化|截屏|截图|排查|调试|测试|测一下|ping|打包|编译|构建|部署|同步|推送|提交|拉取|搜索|找|列出|统计|监控|检查|修复|优化|实现|配置|设置)|把.{1,30}(?:改|修|删|移|放|写|关|开|停|重启|打包|压缩|清|换|置顶|最小化|最大化|提交|推送)|\b(?:please\s+(?:run|check|fix|create|delete|edit|write|install|open|close|kill|restart|start|stop|list|find|search|test|build|deploy|commit|push|pull|ping|curl|inspect|clean)|can\s+you\s+(?:run|check|fix|create|delete|edit|write|install|open|close|kill|restart|start|stop|list|find|search|test|build|deploy|commit|push|pull|ping|inspect|clean))\b/i.test(text);
    if (liveLocalQuery || delegatedAction) return { action: 'chat', useTools: true };
    const informational = /解释|介绍|原理|是什么|如何|怎么|为什么|[?？]|\b(?:explain|describe|what|how|why)\b/i.test(text);
    if (informational) return { action: 'chat', useTools: false };
    return { action: 'chat', useTools: true };
  }
  root.CCodeIntent = { classifyMessage };
})(globalThis);
