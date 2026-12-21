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
  let dark=true,filter='all',importing=false;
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
    if(dark&&!val('themeMeColor'))p.style.setProperty('--id','#F6FAFF');
    if(dark&&!val('themeSurfaceDark'))p.style.setProperty('--samplebg','#252c3c');
    get('app-caption').textContent=val('app_name')||'RustDesk';
    const platform=val('platform'),[name,ext]=ui.targets[platform];
    get('target').textContent=platform==='macos'?'macOS · Intel 和 Apple 芯片':name;
    get('edition').textContent='RustDesk '+(val('version')==='master'?'开发版':val('version'))+' · '+
        (platform==='macos'?'2 份 DMG':ext.toUpperCase());
    get('signed').textContent=({dmg:'DMG 使用临时签名，未经 Apple 公证。',apk:'APK 使用临时测试签名。不同签名无法覆盖安装。',deb:'DEB 适用于 Debian 和 Ubuntu 系统。',exe:'EXE 未使用代码签名证书。'})[ext];
    const plain=platform==='windows-x86';
    p.hidden=plain;

    all('[data-color]').forEach(i=>i.value=color(i.dataset.color));
  }
  get('night').onclick=()=>{dark=!dark;preview();};
  all('[data-color]').forEach(i=>i.oninput=()=>{el(i.dataset.color).value=i.value.toUpperCase();preview();});
  all('[data-reset]').forEach(b=>b.onclick=()=>{el(b.dataset.reset).value='';preview();});
  const perm=Object.keys(ui.permissions);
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
    const t=val('platform'),win=t.startsWith('windows'),android=t==='android',plain=t==='windows-x86';
    limit('android_id',!android?'仅用于 Android':'',true);
    limit('disable_installation',android?'安卓通过系统安装':'',true);
    limit('wallpaper',win||t==='linux'?'':'仅 Windows 和支持此功能的 Linux 桌面可用');
    limit('verification',val('approve')==='click'?'当前使用本机点击确认':'');
    limit('logofile',plain?'32 位 Windows 使用原生图标':'');
    for(const k of ['x_offline',...Object.keys(ui.colors)])limit(k,plain?'Windows 32 位不使用 Flutter':'');
    const preset=val('permission_mode'),locked=['view','full'].includes(preset);
    for(const k of perm){
      const native=!win&&['printer','block_input'].includes(k);
      if(locked) {
        if(!(k in manual))manual[k]=val(k);
        el(k).value=native?'keep':preset==='full'?'Y':'N';
      } else if(k in manual){el(k).value=manual[k];delete manual[k];}
      limit(k,native?'仅 Windows 可用':locked?'由当前权限模式决定':'');
    }
    preview();render();
  }
  ['platform','version','permission_mode','approve'].forEach(k=>el(k).addEventListener('change',update));
  el('theme').onchange=()=>{dark=val('theme')==='dark'||val('theme')==='keep'; preview();};
  form.addEventListener('input',e=>{if(e.target.name&&!e.target.type.includes('file'))preview();});

  function add(item,field){
    const box=el(field), rows=box.value.split(/[\r\n;]+/).filter(s=>s.trim());
    const exists=rows.some(r=>r.split('=')[0].trim().replaceAll('_','-')===item.key);
    if(!exists)rows.push(item.key+'='+item.sample);
    box.value=rows.join('\n');
    box.focus();box.scrollIntoView({block:'center'});
    const i=rows.findIndex(r=>r.split('=')[0].trim().replaceAll('_','-')===item.key);
    const offset=rows.slice(0,i).join('\n').length+(i?1:0);
    box.setSelectionRange(offset+rows[i].indexOf('=')+1,offset+rows[i].length);
  }
  function reason(k){
    if(k.reason)return k.reason;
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
      text.append(node('strong',k.label),node('code',k.key),node('small',[k.group,k.pro?'专业版':'',k.owned?'表单已有':'',why||(k.kind==='Y, N'?'Y 开启 / N 关闭':k.kind)].filter(Boolean).join(' · ')));
      row.append(text);
      if(!why) {
        const actions=node('div','','actions');
        for (const [name,field] of (k.fixed?[['插入固定项','override_settings']]:[['默认','default_settings'],['强制','override_settings']])){
          const b=node('button',name);b.type='button';b.onclick=()=>add(k,field);
          b.setAttribute('aria-label',k.label+' · '+name);actions.append(b);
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
    const obj={schema:'rdgen-zh-2'};
    for (const k of Object.keys(ui.defaults))obj[k]=el(k).disabled?ui.defaults[k]:val(k);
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
    if(src.schema&&src.schema!=='rdgen-zh-2')throw Error();
    if(!src.schema && src.platform==='macos-arm64')src.platform='macos';
    for(const [k,v] of Object.entries(src)){
      if(['schema','csrfmiddlewaretoken'].includes(k)||v===null||v==='')continue;
      let key=Object.hasOwn(aliases,k)?aliases[k]:k,value=String(v);
      if(typeof v==='object'){skipped.add(k);continue;}
      if(k==='permanentPassword'||k==='password'){skipped.add('预置密码');continue;}
      if(Object.hasOwn(flags,k)){key=flags[k];value=(yes(v)!==(k==='denyLan'))?'Y':'N';}
      if(k==='autoClose'){key='idle_minutes';value=yes(v)?'10':'0';}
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
    if(!Object.keys(src).some(k=>Object.hasOwn(out,k)||Object.hasOwn(aliases,k)||Object.hasOwn(flags,k)))throw Error();
    if(out.platform==='windows-x86' && files.logofile){delete files.logofile;skipped.add('应用标志');}
    manual={};
    for(const [k,v] of Object.entries(out))el(k).value=v;
    for(const k of images){
      const data=new DataTransfer();if(files[k])data.items.add(files[k]);el(k).files=data.files;showFile(k);
    }
    dark=val('theme')==='dark'||val('theme')==='keep';tab('basic');update();
    for(const k of Object.keys(out)) {
      if(el(k).disabled && out[k]!==ui.defaults[k] && !(perm.includes(k)&&['view','full'].includes(out.permission_mode))) {
        skipped.add(el(k).labels[0].textContent);
        el(k).value=ui.defaults[k];
      }
    }
    preview();
    notice('已在本机载入，请核对后提交。'+(skipped.size?'本次不采用 · '+[...skipped].slice(0,24).join('、'):''));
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
    get('confirm-target').textContent=get('target').textContent+' · '+get('edition').textContent+' · '+(val('config_name')||val('app_name')||'RustDesk');
    dlg.showModal();
  };
  get('cancel').onclick=()=>dlg.close();
  get('go').onclick=()=>{dlg.close();if(form.reportValidity()){confirmed=true;form.requestSubmit();}};
  window.addEventListener('pageshow',e=>{if(e.persisted){get('submit-build').disabled=false;get('submit-build').textContent='加密并提交构建';}});
  update();
})();
