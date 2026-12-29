// Exports never interpret a link, formula, or markup in connector output.
// The writers are bundled locally and loaded only when a file is requested.
const ink = '202836'
const blue = '2657CB'
const muted = '596475'
const font = 'Arial'

function plain(value:string) {
  return value.replace(/\r\n?/g, '\n')
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uD800-\uDFFF\uFFFE\uFFFF]/gu, '\uFFFD')
}

async function word(title:string, text:string) {
  const {Document, Footer, Packer, PageNumber, Paragraph, Tab, TextRun} = await import('docx')
  const paragraphs = text.split('\n').map(line => new Paragraph({
    spacing:{after:100,line:310},
    children:line.split('\t').flatMap((value,i) => [
      ...(i ? [new TextRun({children:[new Tab()]})] : []),
      new TextRun({text:value, font, size:22, color:ink}),
    ]),
  }))
  const file = new Document({
    title, creator:'Fold', lastModifiedBy:'Fold',
    sections:[{
      properties:{page:{margin:{top:1300,bottom:1300,left:1300,right:1300}}},
      children:[
        new Paragraph({children:[new TextRun({text:'Fold',font,bold:true,color:blue,size:24})]}),
        new Paragraph({children:[new TextRun({text:title,font,bold:true,color:ink,size:46})],
          spacing:{before:130,after:360},keepNext:true}),
        ...paragraphs,
      ],
      footers:{default:new Footer({children:[new Paragraph({children:[
        new TextRun({children:['Fold     /     ',PageNumber.CURRENT,' of ',PageNumber.TOTAL_PAGES],
          color:muted,size:18,font}),
      ]})]})},
    }],
  })
  return Packer.toBlob(file)
}

// Measure in points (one canvas pixel per point), keeping a little extra room
// for font substitution in Office. Do not rely on PowerPoint's edit-time autofit.
function paginate(text:string, size:number, capacity:number) {
  const ctx = document.createElement('canvas').getContext('2d')!
  ctx.font = size + 'px ' + font
  const fits = (s:string) => ctx.measureText(s).width <= 760
  const graphemes = new Intl.Segmenter(undefined, {granularity:'grapheme'})
  const pages:string[][] = [[]]
  let page = pages[0]
  for (const paragraph of text.split('\n')) {
    if (!paragraph.trim() && (!page.length || !page.at(-1))) continue
    const lines:string[] = []
    let line = ''
    for (const word of paragraph.replaceAll('\t', '    ').split(/( +)/)) {
      if (fits(line + word)) { line += word; continue }
      if (line.trim()) lines.push(line.trimEnd())
      line = ''
      if (fits(word)) { line = word.trimStart(); continue }
      // Even long unbroken references and non-Latin text must be printable.
      for (const {segment} of graphemes.segment(word)) {
        if (line && !fits(line + segment)) { lines.push(line); line = '' }
        line += segment
      }
    }
    lines.push(line.trimEnd())
    // Keep a short record together when it fits on a fresh slide.
    if (page.length && lines.length <= capacity && page.length + lines.length > capacity) {
      pages.push(page = [])
    }
    for (const row of lines) {
      if (page.length === capacity) pages.push(page = [])
      if (row || page.length) page.push(row)
    }
  }
  return pages.filter(lines => lines.length).map(lines => lines.join('\n').trimEnd())
}

async function powerpoint(title:string, text:string) {
  const {default:Presentation} = await import('pptxgenjs')
  const file = new Presentation()
  file.layout = 'LAYOUT_WIDE'
  file.author = file.company = 'Fold'
  file.title = title
  file.subject = 'Local connector result'
  const size = text.length <= 160 && text.split('\n').length <= 4 ? 25 : 17
  const lineSpacing = Math.ceil(size * 1.35)
  const pages = paginate(text, size, Math.floor(340 / lineSpacing))
  const base = {x:0.75,w:11.83,fontFace:font,color:ink,margin:0,paraSpaceAfter:0,paraSpaceBefore:0}
  pages.forEach((body, index) => {
    const slide = file.addSlide()
    slide.addText('Fold', {...base,y:0.48,h:0.28,fontSize:15,bold:true,color:blue})
    slide.addText(title, {...base,y:0.87,h:0.64,fontSize:30,bold:true,fit:'shrink'})
    slide.addShape(file.ShapeType.line, {x:0.75,y:1.75,w:11.83,h:0,line:{color:'D7DEE9',width:1}})
    slide.addText(body, {...base,y:2.05,h:4.95,fontSize:size,lineSpacing,valign:'top',fit:'shrink'})
    slide.addText((index+1) + ' / ' + pages.length,
      {...base,x:10.58,w:2,y:0.48,h:0.28,fontSize:12,align:'right',color:muted})
  })
  const blob = await file.write({outputType:'blob',compression:true})
  if (!(blob instanceof Blob)) throw new Error('Could not generate the PowerPoint file.')
  return new Blob([blob], {type:'application/vnd.openxmlformats-officedocument.presentationml.presentation'})
}

export async function exportOffice(format:'docx'|'pptx', title:string, text:string):Promise<void> {
  const heading = plain(title).replace(/\s+/g,' ').trim() || 'Connector result'
  const content = plain(text)
  if (!content.trim()) throw new Error('Choose a result with text to export.')
  const blob = await (format === 'docx' ? word(heading, content) : powerpoint(heading, content))
  const link = document.createElement('a')
  link.download = 'Fold ' + heading.replace(/[\\/:*?"<>|]/g,'-').slice(0,72) + '.' + format
  link.href = URL.createObjectURL(blob)
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
