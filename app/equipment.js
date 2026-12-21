// Inline artwork for the 10 labels emitted by the camera nodes.
function equipmentArt(label) {
  const prefix = 'ts-art-' + (equipmentArt.serial = (equipmentArt.serial || 0) + 1) + '-'
  const rect = (x,y,w,h,fill,r=0) =>
    `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${fill}"/>`
  const dot = (cx,cy,r,fill) => `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${fill}"/>`
  const path = (d,fill) => `<path d="${d}" fill="${fill}"/>`
  const stroke = (d,c,w) => `<path d="${d}" stroke="${c}" stroke-width="${w}" stroke-linecap="round" fill="none"/>`
  const repeat = (n,fn) => Array.from({length:n},(_,i)=>fn(i)).join('')
  const rotate = (angle,art,x=82,y=64) => `<g transform="rotate(${angle} ${x} ${y})">${art}</g>`
  const url = id => 'url(#' + prefix + id + ')'
  let defs = ''
  function gradient(id,colors,axis='x') {
    const radial = axis==='r'
    const tag = radial?'radialGradient':'linearGradient'
    const points = radial ? 'cx=".34" cy=".28" r=".78"' :
      'x2="'+(axis==='y'?0:1)+'" y2="'+(axis==='x'?0:1)+'"'
    defs += `<${tag} id="${prefix+id}" ${points}>`+
      colors.map((color,i)=>`<stop offset="${i/(colors.length-1)}" stop-color="${color}"/>`).join('')+
      `</${tag}>`
    return url(id)
  }
  const black = '#060e19', grey = '#53667a', mint = '#43edd1'
  const body = gradient('body',['#334557','#142131','#09121e'],'xy')
  const rim = gradient('rim',['#9cabbf','#4e627c','#172637'],'xy')
  const metal = gradient('metal',['#7389a2','#eaf3fa','#b2c3d3','#617a92'],'y')
  const gold = gradient('gold',['#c18a32','#ffe5a2','#ecb352','#966124'],'y')
  const plug = rect(24,51,29,26,metal,2)+rect(28,55,7,5,grey,1)+rect(28,68,7,5,grey,1)
  const screw = (x,y) => dot(x,y,3,'#e6ca88')+dot(x,y,1.6,black)
  let art,tilt=-6
  switch(label) {
    case 'web_camera': {
      const glass = gradient('glass',['#34476b','#14233d','#060e1e'],'r')
      art = rect(53,72,58,24,black,5)+rect(53,84,58,3,'#27394e')+
        rect(38,39,88,44,rim,11)+rect(40,41,84,40,black,9)+rect(42,42,80,36,body,8)+
        dot(82,60,18,black)+dot(82,60,15.5,rim)+dot(82,60,12.5,black)+
        dot(82,60,10.5,glass)+dot(81,60,6,'#0b1529')+dot(79,57,3.5,'#90b1d7')+
        dot(85,62,1.4,'#587baf')+dot(115,60,2,mint)
      break
    }
    case '5V4A':
      art = [46,73].map(y=>rect(26,y,26,7,metal,3)+rect(46,y,9,7,grey,1)).join('')+
        stroke('M106 63h13q14 0 14 14v14',black,6)+
        rect(45,39,13,48,black,5)+rect(51,32,67,64,black,10)+
        rect(51,30,67,62,body,10)+rect(54,35,3,52,'#465768',1)+
        rect(65,48,44,26,'#435465',4)+
        '<text x="87" y="65" text-anchor="middle" font-family="Arial,sans-serif" font-size="12" font-weight="700" fill="#e5eff9">5V 4A</text>'+
        dot(105,83,2,mint)
      break
    case 'hdmi': {
      const wire = d => stroke(d,black,8)+stroke(d,'#344255',3)
      const end = rect(50,28,31,16,body,3)+rect(45,31,9,10,black,1)+
        rect(80,30,16,12,gold,1)+rect(93,31,3,10,'#9a742f')+
        repeat(3,i=>rect(53+i*4,31,2,10,grey,1))
      art = repeat(3,i=>`<ellipse cx="82" cy="64" rx="${38-i*6}" ry="${30-i*6}" fill="none" stroke="${body}" stroke-width="8"/>`)+
        wire('M53 88C22 83 20 36 53 36')+end+
        rotate(180,wire('M53 88C22 83 20 36 53 36')+end)+rect(98,40,7,18,'#506273',2)
      tilt=-15
      break
    }
    case 'jetson': {
      const blade = path('M69 67Q55 62 53 51Q61 45 68 46Q62 57 69 67','#5c7082')
      art = rect(30,32,101,68,'#092a22',5)+rect(30,29,101,68,'#0d7358',5)+
        rect(40,31,74,8,black,1)+repeat(17,i=>rect(44+i*4,32,2,5,gold))+
        rect(37,40,70,52,black,2)+repeat(16,i=>rect(40+i*4,42,2,48,'#3b505f'))+
        rect(46,41,50,50,body,4)+dot(71,66,23,black)+
        repeat(9,i=>rotate(i*40,blade,71,66))+dot(71,66,9,grey)+dot(71,66,7,body)+
        repeat(3,i=>rect(110,39+i*18,24,15,metal,2)+rect(129,41+i*18,5,11,grey,1))+
        rect(26,48,11,15,black,2)+rect(26,70,11,12,metal,1)+
        screw(35,34)+screw(125,34)+screw(35,92)
      break
    }
    case 'pi': {
      const pcb=gradient('pcb',['#22aa65','#07924f','#007949'],'xy')
      const port=(x,y,w,h)=>rect(x,y+2,w,h,'#293d4b',2)+rect(x,y,w,h,metal,2)+rect(x+w-4,y+1,4,h-2,'#465b71',1)
      art=rect(20,26,121,82,'#035834',7)+rect(20,22,121,82,pcb,7)+
        rect(33,25,87,10,black,2)+repeat(20,i=>rect(36+4.2*i,26,2.2,7,gold))+
        screw(26,28)+screw(26,97)+screw(111,98)+screw(111,41)+
        rect(20,50,8,23,'#214b3c',1)+rect(32,44,19,20,body,2)+
        rect(35,47,13,14,rim,2)+rect(100,49,13,20,body,1)+
        repeat(5,i=>rect(101+i*2.5,74,1.8,9,metal))+
        rect(45,73,8,17,black,1)+rect(46,74,3,15,'#eee6d6')+
        port(117,31,28,20)+port(117,56,28,20)+port(115,80,30,21)+
        rect(34,93,19,13,metal,2)+rect(60,95,15,11,metal,2)+rect(83,95,15,11,metal,2)+
        dot(76,64,28,'#fff')+'<image href="/pi-symbol.png" x="48" y="36" width="56" height="56"/>'
      tilt=0
      break
    }
    case 'microphone': {
      const mesh = gradient('mesh',['#6e8397','#dee9ef','#768da1','#46576b'])
      art = rect(75,73,14,25,body,4)+rect(55,94,54,10,black,5)+rect(57,92,50,8,rim,4)+
        stroke('M57 55v5a25 25 0 0 0 50 0v-5',black,6)+
        rect(64,20,36,56,black,18)+rect(65,20,34,42,mesh,17)+
        repeat(6,i=>rect(70,30+i*4,24,2.3,'#26394b',1))+
        path('M65 51H99V60A17 17 0 0 1 65 60Z',body)+rect(65,51,34,3,gold)+
        dot(82,64,3,mint)+dot(57,56,4,grey)+dot(107,56,4,grey)
      break
    }
    case 'screw_driver': {
      const grip = gradient('orange',['#ffcb66','#fcaa28','#db630d'],'y')
      art = rect(32,60,54,8,metal,2)+path('M21 64 31 59H39V69H31Z',grey)+
        rect(74,48,14,32,body,4)+rect(84,46,57,36,grip,16)+
        rect(93,50,40,5,'#ffe09e',3)+rect(93,61,41,7,'#7d370f',3)+
        rect(93,73,40,4,'#9c4009',2)+rect(83,49,5,30,'#152235',2)
      tilt=-33
      break
    }
    case 'sd-reader':
      art = plug+path('M100 46H131L141 56V86H100Z','#264893')+
        rect(119,51,11,29,'#e9f4ff',1)+rect(121,54,7,15,'#2479d4',1)+
        rect(47,43,69,46,black,5)+rect(47,40,69,46,body,5)+
        rect(109,46,5,35,black,2)+dot(57,63,2,mint)+
        '<text x="83" y="69" font-family="Arial,sans-serif" font-size="18" font-weight="700" text-anchor="middle" fill="#eaf4ff">SD</text>'
      break
    case 'speaker': {
      const cone = gradient('cone',['#74889b','#263643','#121f2e'],'r')
      const driver = x => dot(x,62,21,black)+dot(x,62,18,rim)+dot(x,62,16,black)+
        dot(x,62,14,cone)+dot(x,62,7,black)+dot(x,62,5.5,body)
      art = rect(39,84,18,12,black,3)+rect(107,84,18,12,black,3)+
        rect(28,36,108,56,black,8)+rect(28,34,108,54,body,8)+
        driver(57)+driver(107)+dot(82,43,2,mint)
      break
    }
    case 'usb-serial':
      art = plug+repeat(5,i=>rect(108,47+i*8,30,4,gold,1))+
        rect(47,44,73,46,'#85252b',4)+rect(47,41,73,46,'#cc4041',4)+
        rect(47,48,13,32,metal,2)+rect(110,43,11,42,body,2)+
        repeat(7,i=>rect(69+i*5,49,2.5,30,metal))+
        rect(65,53,39,22,body,2)+dot(71,59,2,grey)+dot(55,45,2,mint)
      break
    default:
      art = path('M82 25 122 45 82 66 42 45Z',rim)+
        path('M42 48 80 69V105L42 84Z',body)+path('M84 69 122 48V84L84 105Z',grey)
  }
  return `<svg class="equipment-art" viewBox="0 0 164 128" width="100%" height="100%" aria-hidden="true" focusable="false"><defs>${defs}</defs><g style="filter:drop-shadow(0 6px 8px rgba(19,39,64,.25))">${rotate(tilt,art)}</g></svg>`
}
