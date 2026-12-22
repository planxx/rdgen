(() => {
  'use strict';
  const get = id => document.getElementById(id);
  const ui = JSON.parse(get('builder-ui').textContent);
  const form = get('builder');
  const el = name => form.elements.namedItem(name);
  const val = name => el(name).value;
  const all = s => Array.from(document.querySelectorAll(s));
  const node = (tag, text, cls='') => {
    const n = document.createElement(tag); n.textContent=text; n.className=cls; return n;
  };
  const tabs = all('[data-tab]');
  function tab(name) {
    tabs.forEach(t => {
      const active=t.dataset.tab===name;
      t.setAttribute('aria-pressed',String(active));
      get('panel-'+t.dataset.tab).hidden=!active;
    });
  }
  tabs.forEach(t=>t.onclick=()=>tab(t.dataset.tab));
  const reveal = input => {const p=input.closest('.panel');if(p)tab(p.id.slice(6));};
  form.addEventListener('invalid',e=>reveal(e.target),true);
  all('[data-error]').forEach(a=>a.onclick=()=>reveal(el(a.dataset.error)));
  const first = document.querySelector('.panel .errorlist');
  tab(first ? first.closest('.panel').id.slice(6) : 'basic');
  function notice(msg) {
    get('notice').textContent=msg;
    get('notice').hidden=!msg;
    if(msg)get('notice').scrollIntoView({block:'nearest'});
  }
  const systemDark=window.matchMedia('(prefers-color-scheme: dark)');
  const themeDark=()=>val('theme')==='dark'||(val('theme')==='system'&&systemDark.matches);
  let dark=themeDark(),filter='all',importing=false;
  const pending=new Map();
  el('api_server').setAttribute('aria-describedby','api-check');
  function color(k) {
    const v=val(k).replace(/^#/,'');
    return '#'+(/^[0-9a-f]{6}$/i.test(v)?v:ui.colors[k]);
  }
  function preview(){
    const p=document.querySelector('.preview'),accent=color('themeColor');
    const hex=accent.slice(1).match(/../g).map(s=>parseInt(s,16));
    const light=hex[0]*.299+hex[1]*.587+hex[2]*.114>153;
    for(const [k,v] of Object.entries({
      samplebg:color(dark?'themeSurfaceDark':'themeSurfaceLight'),samplefg:dark?'#FAFAFA':'#191B22',
      action:accent,id:color('themeMeColor'),buttonfg:light?'#101318':'#FFFFFF'
    }))p.style.setProperty('--'+k,v);
    get('night').textContent=dark?'深色预览':'浅色预览';
    get('night').setAttribute('aria-label',dark?'切换到浅色预览':'切换到深色预览');
    p.classList.toggle('dark',dark);
    get('app-caption').textContent=val('app_name')||'RustDesk';
    const platform=val('platform'),[name,kind]=ui.summaries[platform];
    get('target').textContent=name;
    get('edition').textContent='RustDesk '+(val('version')==='master'?'开发版':val('version'))+' · '+kind;
    get('signed').textContent=({
      macos:'DMG 使用临时签名，未经 Apple 公证。',
      android:'APK 使用临时测试签名。不同签名无法覆盖安装。',
      linux:'两种架构均生成 DEB、RPM、SUSE RPM、AppImage 和 Flatpak。Arch Linux 另提供 x86_64 软件包。',
      windows:'EXE 和 MSI 未使用代码签名证书。',
      'windows-x86':'32 位 EXE 未使用代码签名证书。'
    })[platform];
    const plain=platform==='windows-x86';
    p.hidden=plain;

    all('[data-color]').forEach(i=>i.value=color(i.dataset.color));
  }
  get('night').onclick=()=>{dark=!dark;preview();};
  all('[data-color]').forEach(i=>i.oninput=()=>{el(i.dataset.color).value=i.value.toUpperCase();preview();});
  all('[data-reset]').forEach(b=>b.onclick=()=>{el(b.dataset.reset).value='';preview();});
  const perm=Object.keys(ui.permissions);
  const supports=key=>!ui.platforms[key]||ui.platforms[key].includes(val('platform'));
  const permLabel=k=>el(k).labels[0].textContent.trim();
  let manual={};
  function limit(key,reason,hide=false) {
    const input=el(key),parent=input.closest('.setting');
    input.disabled=!!reason;
    parent.hidden=!!reason&&hide;
    const help=parent.querySelector('.why');
    if(help){help.textContent=reason||'';help.hidden=!reason;}
    parent.querySelectorAll('input[type=color],button[data-reset]').forEach(n=>n.disabled=!!reason);
  }
  function update() {
    const t=val('platform'),android=t==='android',plain=t==='windows-x86';
    limit('android_id',!android?'仅用于 Android':'',true);
    limit('disable_installation',android?'安卓通过系统安装':'',true);
    limit('wallpaper',supports('allow-remove-wallpaper')?'':'仅 Windows 和支持此功能的 Linux 桌面可用',true);
    limit('idle_minutes',val('auto_close')==='Y'?'':'空闲自动断开已关闭',true);
    el('idle_minutes').required=val('auto_close')==='Y';
    limit('verification',val('approve')==='click'?'当前使用本机点击确认':'');
    limit('logofile',plain?'32 位 Windows 使用原生图标':'');
    for(const k of ['x_offline',...Object.keys(ui.colors)])limit(k,plain?'Windows 32 位不使用 Flutter':'');
    const preset=val('permission_mode'),locked=['view','full'].includes(preset);
    for(const k of perm){
      const native=!supports(ui.permissions[k]);
      if(locked) {
        if(!(k in manual))manual[k]=val(k);
        el(k).value=preset==='full'?'Y':'N';
      } else if(k in manual){el(k).value=manual[k];delete manual[k];}
      limit(k,native?'仅 Windows 可用':locked?'由当前权限模式决定':'',native);
    }
    preview();render();
  }
  ['platform','version','permission_mode','approve','auto_close'].forEach(k=>el(k).addEventListener('change',update));
  el('theme').onchange=()=>{dark=themeDark(); preview();};
  form.addEventListener('input',e=>{if(e.target.name&&!e.target.type.includes('file'))preview();});

  const keyOf=row=>row.split('=')[0].trim().replaceAll('_','-');
  const fillStatus=get('fill-status');
  get('fill-defaults').onclick=()=>{
    const box=el('default_settings');
    const used=new Set([box.value,val('override_settings')].flatMap(s=>s.split(/[\r\n;]+/).map(keyOf)));
    const extra=Object.entries(ui.default_rules).filter(([key])=>!used.has(key)).map(([k,v])=>k+'='+v);
    if(!extra.length){
      fillStatus.textContent='没有缺少的默认项。';
      return;
    }
    const text=[box.value.trimEnd(),...extra].filter(Boolean).join('\n');
    if(text.length>box.maxLength){
      fillStatus.textContent='剩余空间不足，未更改配置。';
      return;
    }
    box.value=text;
    render();
    fillStatus.textContent='已补齐 '+extra.length+' 项。';
  };
  for(const field of ['default_settings','override_settings']){
    el(field).addEventListener('input',()=>{fillStatus.textContent='';});
  }
  function advancedValue(k){
    if(pending.has(k.key))return pending.get(k.key);
    for(const box of ['override_settings','default_settings']){
      const row=val(box).split(/[\r\n;]+/).find(x=>keyOf(x)===k.key);
      if(row&&/^[YN]$/.test(row.split('=')[1]?.trim()))return row.split('=')[1].trim();
    }
    if(k.key==='use-texture-render')return ['linux','windows'].includes(val('platform'))?'Y':'N';
    return k.switch||k.sample;
  }
  function shortcut(k){
    let dest=el(k.control);
    if(k.control==='idle_minutes'&&dest.disabled)dest=el('auto_close');
    if(perm.includes(k.control)&&dest.disabled)dest=el('permission_mode');
    if(k.control==='verification'&&dest.disabled)dest=el('approve');
    reveal(dest);dest.focus();dest.scrollIntoView({block:'center'});
  }
  function add(item,field,value){
    const box=el(field), rows=box.value.split(/[\r\n;]+/).filter(s=>s.trim());
    const at=rows.findIndex(r=>keyOf(r)===item.key);
    if(at<0)rows.push(item.key+'='+value);
    else if(item.kind==='Y, N')rows[at]=item.key+'='+value;
    pending.delete(item.key);
    fillStatus.textContent='';
    box.value=rows.join('\n');
    box.focus();box.scrollIntoView({block:'center'});
    const i=rows.findIndex(r=>r.split('=')[0].trim().replaceAll('_','-')===item.key);
    const offset=rows.slice(0,i).join('\n').length+(i?1:0);
    box.setSelectionRange(offset+rows[i].indexOf('=')+1,offset+rows[i].length);
  }
  function reason(k){
    if(k.reason)return k.reason;
    if(k.control==='disable_installation'&&val('platform')==='android')return '安卓通过系统安装';
    if(k.missing.includes(val('version')))return '当前版本不支持';
    if(k.targets.length&&!k.targets.includes(val('platform')))return '当前平台不支持';
    return '';
  }
  function render(){
    const search=get('search').value.trim().toLowerCase(), list=get('key-results');
    const results=ui.keys.filter(k=>(filter==='all'||(filter==='available'?!reason(k):k[filter]))&&
      [k.group,k.label,k.key].join(' ').toLowerCase().includes(search));
    get('count').textContent=results.length+' / '+ui.keys.length;
    list.replaceChildren();
    if(!results.length)list.append(node('p','没有匹配项，请修改关键词或筛选条件。','note'));
    results.forEach(k=>{
      const row=node('div','','row'),text=node('div',''),why=reason(k);
      const inverse=/^(disable-|hide-)/.test(k.key);
      const positive=!k.control&&inverse&&k.kind==='Y, N'?k.label.replace(/^(禁用|禁止)/,'').replace('隐藏','显示').replace(/^静音$/,'播放远端声音'):k.label;
      const label=k.control?permLabel(k.control):positive;
      let detail=why||k.kind;
      if(!why&&k.control){
        const field=el(k.control);
        detail=field.options?field.selectedOptions[0]?.textContent||'在表单中设置':'在表单中设置';
        if(k.control==='idle_minutes'&&field.disabled)detail='空闲断开已关闭';
      }else if(!why&&k.kind==='Y, N'){
        detail=inverse?'允许写入 N，禁止写入 Y':'允许写入 Y，禁止写入 N';
        if(k.key==='use-texture-render'&&val('platform')==='windows')detail='Windows 10 及以上默认允许';
      }
      text.append(node('strong',label),node('code',k.key),node('small',[k.group,k.pro?'专业版':'',k.owned?'表单已有':'',detail].filter(Boolean).join(' · ')));
      row.append(text);
      if(!why&&k.control){
        const b=node('button','去设置');b.type='button';b.onclick=()=>shortcut(k);
        b.setAttribute('aria-label','设置'+label);row.append(b);
      }else if(!why){
        const actions=node('div','','actions');
        let value=advancedValue(k);
        if(k.kind==='Y, N'){
          const picker=node('select','');picker.setAttribute('aria-label',label);picker.dataset.key=k.key;
          for(const [title,v] of [['允许',inverse?'N':'Y'],['禁止',inverse?'Y':'N']])picker.add(new Option(title,v));
          picker.value=value;picker.onchange=()=>{value=picker.value;pending.set(k.key,value);};
          actions.append(picker);
        }
        for(const [name,field] of (k.fixed?[['插入固定项','override_settings']]:[['默认','default_settings'],['强制','override_settings']])){
          const b=node('button',name);b.type='button';b.onclick=()=>add(k,field,value);
          b.setAttribute('aria-label',label+' · '+name);actions.append(b);
        }
        row.append(actions);
      }
      list.append(row);
    });
    list.scrollTop=0;
  }
  all('[data-filter]').forEach(b=>b.onclick=()=>{
    filter=b.dataset.filter;all('[data-filter]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));render();
  });
  form.addEventListener('change',e=>{
    if(e.target.name&&e.target.type!=='file'&&!['platform','version','permission_mode','approve','auto_close'].includes(e.target.name))render();
  });
  get('search').oninput=render;
  get('search').onkeydown=e=>{if(e.key==='Enter')e.preventDefault();};
  const images=['iconfile','logofile'];
  function showFile(k) {
    const input=el(k),file=input.files[0],img=input.closest('.setting').querySelector('img');
    if(img.src)URL.revokeObjectURL(img.src);
    if(file&&(file.size>2097152||file.type!=='image/png')){
      input.value='';notice('请使用 2 MiB 以内的 PNG 图片。');
    }
    img.hidden=!input.files.length;
    document.querySelector('[data-clear="'+k+'"]').hidden=img.hidden;
    if(!img.hidden)img.src=URL.createObjectURL(file);else img.removeAttribute('src');
  }
  images.forEach(k=>el(k).onchange=()=>showFile(k));
  all('[data-clear]').forEach(b=>b.onclick=()=>{el(b.dataset.clear).value='';showFile(b.dataset.clear);});
  const asURL=file=>new Promise((done,fail)=>{
    const reader=new FileReader();reader.onload=()=>done(reader.result);reader.onerror=fail;reader.readAsDataURL(file);
  });
  const unsafeLine=row=>{
    const key=row.split('=')[0].trim().replaceAll('_','-');
    return row.trim()&&(!row.includes('=')||!ui.keys.some(k=>k.key===key&&!k.reason));
  };
  get('save').onclick=async()=>{
    const obj={schema:'rdgen-zh-3'};
    for (const k of Object.keys(ui.defaults))obj[k]=el(k).disabled&&!perm.includes(k)?ui.defaults[k]:val(k);
    if([obj.default_settings,obj.override_settings].some(s=>s.split(/[\r\n;]+/).some(unsafeLine))){
      notice('请先移除不支持的高级键。配置文件不能包含凭据。');return;
    }
    try{
      for(const k of images)if(!el(k).disabled&&el(k).files[0])obj[k]=await asURL(el(k).files[0]);
      const blob=new Blob([JSON.stringify(obj,null,2)],{type:'application/json'});
      const a=node('a','');a.href=URL.createObjectURL(blob);
      a.download=(obj.config_name||obj.app_name||'RDGen').replace(/[^a-zA-Z0-9_-]/g,'_')+'.json';
      a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
      notice('已导出本地 JSON。文件包含服务器地址和所选图片，请妥善保管。');
    }catch{notice('导出失败，请重新选择图片后再试。');}
  };
  const aliases={
    exename:'config_name',appname:'app_name',serverIP:'id_server',serverPort:'server_port',key:'public_key',
    apiServer:'api_server',androidappid:'android_id',compname:'company',urlLink:'site_url',downloadLink:'download_url',
    passApproveMode:'approve',verificationMethod:'verification',permissionsType:'permission_mode',
    themeDorO:'theme_mode',defaultManual:'default_settings',overrideManual:'override_settings',
    iconbase64:'iconfile',logobase64:'logofile'
  };
  const flags={enableKeyboard:'keyboard',enableClipboard:'clipboard',enableFileTransfer:'file_transfer',
    enableAudio:'audio',enableTCP:'tunnel',enableRemoteRestart:'restart',enableRecording:'record',
    enableBlockingInput:'block_input',enableRemoteModi:'remote_config',enablePrinter:'printer',
    enableCamera:'camera',enableTerminal:'terminal',enableDirectIP:'direct_ip',removeWallpaper:'wallpaper',
    xOffline:'x_offline',removeNewVersionNotif:'no_update',denyLan:'lan_discovery'};
  const yes=v=>[true,'true','on','Y',1,'1'].includes(v);
  function load(src) {
    if(!src||typeof src!=='object'||Array.isArray(src))throw Error();
    const out={...ui.defaults},files={},skipped=new Set();
    if(src.schema&&!['rdgen-zh-2','rdgen-zh-3'].includes(src.schema))throw Error();
    let legacy=false,delaySkipped=false;
    if(!src.schema && src.platform==='macos-arm64')src.platform='macos';
    for(const [k,v] of Object.entries(src)){
      if(['schema','csrfmiddlewaretoken'].includes(k)||v===null||v==='')continue;
      let key=Object.hasOwn(aliases,k)?aliases[k]:k,value=String(v);
      if(typeof v==='object'){skipped.add(k);continue;}
      if(k==='delayFix'){delaySkipped=yes(v);continue;}
      if(value==='keep'&&Object.hasOwn(out,key)&&el(key).options){legacy=true;continue;}
      if(k==='permanentPassword'||k==='password'){skipped.add('预置密码');continue;}
      if(Object.hasOwn(flags,k)){key=flags[k];value=(yes(v)!==(k==='denyLan'))?'Y':'N';}
      if(k==='autoClose'){key='auto_close';value=yes(v)?'Y':'N';}
      if(k==='idle_minutes'&&!Object.hasOwn(src,'auto_close')){
        out.auto_close=value==='0'?'N':'Y';if(value==='0')continue;
      }
      if(k==='installation'||k==='settings'){
        if(![k+'Y',k+'N'].includes(v)){skipped.add(k);continue;}
        key='disable_'+k;value=v===k+'N'?'Y':'N';
      }
      if(images.includes(key)){
        if(!/^data:image\/png;base64,[A-Za-z0-9+/]+=*$/.test(value)||value.length>2800000){skipped.add(k);continue;}
        const raw=Uint8Array.from(atob(value.split(',')[1]),c=>c.charCodeAt(0));
        files[key]=new File([raw],key+'.png',{type:'image/png'});continue;
      }
      if(!Object.hasOwn(out,key)){if(v!==false)skipped.add(k);continue;}
      if(key.endsWith('_settings')&&!key.startsWith('disable_')){
        value=value.split(/[\r\n;]+/).filter(row=>{if(unsafeLine(row)){skipped.add('高级设置中的受限或未知键');return false;}return true;}).join('\n');
      }
      if(el(key).options&&![...el(key).options].some(o=>o.value===value)){skipped.add(k);continue;}
      if(el(key).maxLength>0&&value.length>el(key).maxLength){skipped.add(k);continue;}
      out[key]=value;
    }
    if(!Object.keys(src).some(k=>Object.hasOwn(out,k)||Object.hasOwn(aliases,k)||Object.hasOwn(flags,k)||['installation','settings','autoClose'].includes(k)))throw Error();
    if(out.platform==='windows-x86' && files.logofile){delete files.logofile;skipped.add('应用标志');}
    // Move older explicit overrides onto the matching controls before applying new defaults.
    if(src.schema!=='rdgen-zh-3'){
      for(const field of ['override_settings','default_settings']){
        out[field]=out[field].split(/[\r\n;]+/).filter(row=>{
          const item=ui.keys.find(x=>x.key===keyOf(row));
          const k=item?.control, value=row.slice(row.indexOf('=')+1).trim();
          if(!k||!el(k).options||k.startsWith('disable_'))return true;
          const scope=k==='verification'?'default_settings':'override_settings';
          if(field!==scope||!['approve','verification','direct_ip','auto_close','lan_discovery','wallpaper','permission_mode',...perm].includes(k))return true;
          if(![...el(k).options].some(o=>o.value===value))return true;
          if(src.schema==='rdgen-zh-2'&&src[k]&&src[k]!=='keep'&&out[k]!==value)return true;
          out[k]=value;return false;
        }).join('\n');
      }
    }
    manual={};pending.clear();fillStatus.textContent='';
    for(const [k,v] of Object.entries(out))el(k).value=v;
    for(const k of images){
      const data=new DataTransfer();if(files[k])data.items.add(files[k]);el(k).files=data.files;showFile(k);
    }
    dark=themeDark();tab('basic');update();
    for(const k of Object.keys(out)) {
      if(el(k).disabled && out[k]!==ui.defaults[k] && !(perm.includes(k)&&['view','full'].includes(out.permission_mode))) {
        skipped.add(el(k).labels[0].textContent);
        el(k).value=ui.defaults[k];
      }
    }
    update();
    notice('已在本机载入，请核对后提交。'+(legacy?'旧版未指定的选项已换为明确默认值，请检查会话权限。':'')+
      (delaySkipped?'第三方 API 延迟补丁未导入，保留安全握手。':'')+(skipped.size?'本次不采用 · '+[...skipped].slice(0,24).join('、'):''));
  }
  get('load').onclick=()=>get('load-file').click();
  get('load-file').onchange=async e=>{
    const f=e.target.files[0];if(!f)return;
    importing=true;
    try{if(f.size>6000000)throw Error();load(JSON.parse(await f.text()));}
    catch{notice('无法读取配置，请使用有效的 RDGen JSON 文件。');}
    finally{e.target.value='';importing=false;}
  };
  const dlg=get('confirm-build');
  let confirmed=false;
  form.onsubmit=e=>{
    if(confirmed){
      confirmed=false;
      get('submit-build').disabled=true;
      get('submit-build').textContent='正在加密提交…';
      return;
    }
    e.preventDefault();
    if(importing)return;
    const prefix=val('config_name').trim()||val('app_name').trim()||'RustDesk';
    const summary=get('confirm-target');
    summary.textContent=get('target').textContent+' · '+get('edition').textContent;
    for(const suffix of ui.download_suffixes[val('platform')]){
      summary.append(node('small',prefix+suffix));
    }
    const enabled=perm.filter(k=>supports(ui.permissions[k])&&val(k)==='Y');
    const sensitive=enabled.filter(k=>['terminal','camera','file_transfer','remote_config','restart'].includes(k));
    const policy=val('direction')==='outgoing'?'仅发起连接。':
      '允许 '+enabled.length+' 项会话权限'+(sensitive.length?'，包括'+sensitive.map(permLabel).join('、'):'')+'。';
    get('confirm-permissions').textContent=policy+(val('direction')==='outgoing'?'':'这些权限将覆盖被控端已保存的同名设置。');
    dlg.showModal();
  };
  get('cancel').onclick=()=>dlg.close();
  get('go').onclick=()=>{dlg.close();if(form.reportValidity()){confirmed=true;form.requestSubmit();}};
  window.addEventListener('pageshow',e=>{if(e.persisted){get('submit-build').disabled=false;get('submit-build').textContent='加密并提交构建';}});
  update();
})();
