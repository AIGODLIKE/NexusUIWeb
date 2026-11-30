import { cp, mkdir, readFile, readdir, rename, rm, writeFile } from 'node:fs/promises'
import { createHash } from 'node:crypto'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import * as esbuild from 'esbuild'

const toolsDir = path.dirname(fileURLToPath(import.meta.url))
const rootDir = path.resolve(toolsDir, '..')
const demoDir = path.resolve(rootDir, '..')
const repoRoot = path.resolve(demoDir, '../../..')
const outDir = path.join(demoDir, 'web')
const stagingDir = path.join(rootDir, '.cache/web-build')
const sdkDir = path.join(repoRoot, 'nexus_web/websdk')
const excalidrawAssetsDir = path.join(
  rootDir,
  'node_modules/@excalidraw/excalidraw/dist/excalidraw-assets'
)
const excalidrawDistDir = path.dirname(excalidrawAssetsDir)
const excalidrawProductionLicenseName = 'excalidraw.production.min.js.LICENSE.txt'
const scriptName = 'app-external-files-ready-v3.js'
const styleName = 'app-external-files-ready-v3.css'
const htmlName = 'index-external-files-ready-v3.html'
const excalidrawChineseLocaleName = 'locales/zh-CN-json-62d636303447fe79db54.js'
const excalidrawVendorName = 'vendor-ef3c5d81a00ef582b871.js'
const sdkNames = ['nexus-file-input-takeover.js', 'nexus-download-takeover.js']
const excalidrawFontNames = [
  'Assistant-Bold.woff2',
  'Assistant-Medium.woff2',
  'Assistant-Regular.woff2',
  'Assistant-SemiBold.woff2',
  'Cascadia.woff2',
  'Virgil.woff2',
]
const excalidrawRuntimeNames = [
  ...excalidrawFontNames,
  excalidrawChineseLocaleName,
  excalidrawVendorName,
  `${excalidrawVendorName}.LICENSE.txt`,
]
const excalidrawAndFontLicenseNotice = `@excalidraw/excalidraw 0.16.4

MIT License

Copyright (c) 2020 Excalidraw

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

Bundled fonts used by Excalidraw:
- Assistant: Copyright 2020 The Assistant Project Authors
  (https://github.com/hafontia/Assistant). Copyright 2010 The Source Sans Pro
  Authors (https://github.com/adobe-fonts/source-sans-pro). "Source" is a
  Reserved Font Name and a trademark of Adobe Systems Incorporated.
- Cascadia Code: Copyright (c) 2019 Microsoft Corporation. "Cascadia Code" is
  a Reserved Font Name and a trademark of Microsoft.
- Virgil: Copyright (c) 2011 Your Own Font Foundry. The font is distributed by
  the Excalidraw Virgil project under OFL-1.1; its license is Copyright (c)
  2021-present Ellinor Rapp, with Reserved Font Name "Virgil".

The font binaries are kept unmodified from the Excalidraw 0.16.4 npm package
and are distributed under the SIL Open Font License, Version 1.1.

-----------------------------------------------------------
SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007
-----------------------------------------------------------

PREAMBLE
The goals of the Open Font License (OFL) are to stimulate worldwide
development of collaborative font projects, to support the font creation
efforts of academic and linguistic communities, and to provide a free and
open framework in which fonts may be shared and improved in partnership
with others.

The OFL allows the licensed fonts to be used, studied, modified and
redistributed freely as long as they are not sold by themselves. The
fonts, including any derivative works, can be bundled, embedded,
redistributed and/or sold with any software provided that any reserved
names are not used by derivative works. The fonts and derivatives,
however, cannot be released under any other type of license. The
requirement for fonts to remain under this license does not apply
to any document created using the fonts or their derivatives.

DEFINITIONS
"Font Software" refers to the set of files released by the Copyright
Holder(s) under this license and clearly marked as such. This may
include source files, build scripts and documentation.

"Reserved Font Name" refers to any names specified as such after the
copyright statement(s).

"Original Version" refers to the collection of Font Software components as
distributed by the Copyright Holder(s).

"Modified Version" refers to any derivative made by adding to, deleting,
or substituting -- in part or in whole -- any of the components of the
Original Version, by changing formats or by porting the Font Software to a
new environment.

"Author" refers to any designer, engineer, programmer, technical
writer or other person who contributed to the Font Software.

PERMISSION & CONDITIONS
Permission is hereby granted, free of charge, to any person obtaining
a copy of the Font Software, to use, study, copy, merge, embed, modify,
redistribute, and sell modified and unmodified copies of the Font
Software, subject to the following conditions:

1) Neither the Font Software nor any of its individual components,
in Original or Modified Versions, may be sold by itself.

2) Original or Modified Versions of the Font Software may be bundled,
redistributed and/or sold with any software, provided that each copy
contains the above copyright notice and this license. These can be
included either as stand-alone text files, human-readable headers or
in the appropriate machine-readable metadata fields within text or
binary files as long as those fields can be easily viewed by the user.

3) No Modified Version of the Font Software may use the Reserved Font
Name(s) unless explicit written permission is granted by the corresponding
Copyright Holder. This restriction only applies to the primary font name as
presented to the users.

4) The name(s) of the Copyright Holder(s) or the Author(s) of the Font
Software shall not be used to promote, endorse or advertise any
Modified Version, except to acknowledge the contribution(s) of the
Copyright Holder(s) and the Author(s) or with their explicit written
permission.

5) The Font Software, modified or unmodified, in part or in whole,
must be distributed entirely under this license, and must not be
distributed under any other license. The requirement for fonts to
remain under this license does not apply to any document created
using the Font Software.

TERMINATION
This license becomes null and void if any of the above conditions are
not met.

DISCLAIMER
THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT
OF COPYRIGHT, PATENT, TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL THE
COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
INCLUDING ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL
DAMAGES, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM
OTHER DEALINGS IN THE FONT SOFTWARE.
`
async function excalidrawPrebundledNotice() {
  const notice = JSON.parse(await readFile(
    path.join(rootDir, 'licenses/excalidraw-0.16.4.json'), 'utf8'
  ))
  for (const [name, expectedHash] of Object.entries(notice.files)) {
    const content = await readFile(path.join(excalidrawDistDir, name))
    if (createHash('sha256').update(content).digest('hex') !== expectedHash) {
      throw new Error(`Excalidraw 预打包产物已变化，须重新核对内部组件与许可：${name}`)
    }
  }
  return notice.text.trim()
}

async function packageRecordForInput(inputName) {
  const absoluteInput = path.isAbsolute(inputName) ? inputName : path.resolve(rootDir, inputName)
  const nodeModulesDir = path.join(rootDir, 'node_modules')
  let current = path.dirname(absoluteInput)

  while (current.startsWith(`${nodeModulesDir}${path.sep}`)) {
    const manifestPath = path.join(current, 'package.json')
    try {
      const manifest = JSON.parse(await readFile(manifestPath, 'utf8'))
      if (
        typeof manifest.name !== 'string' ||
        typeof manifest.version !== 'string' ||
        typeof manifest.license !== 'string'
      ) {
        throw new Error(`运行依赖缺少名称、版本或许可证声明：${manifestPath}`)
      }
      return {
        key: `${manifest.name}@${manifest.version}`,
        license: manifest.license,
        name: manifest.name,
        root: current,
        version: manifest.version,
      }
    } catch (error) {
      if (error?.code !== 'ENOENT') throw error
    }
    current = path.dirname(current)
  }
  return null
}

async function bundledPackageRecords(metafile) {
  const records = new Map()
  for (const inputName of Object.keys(metafile.inputs)) {
    const record = await packageRecordForInput(inputName)
    if (record) records.set(record.key, record)
  }
  return [...records.values()].sort((left, right) => left.key.localeCompare(right.key))
}

async function packageLicenseNotice(record) {
  const licenseFileNames = (await readdir(record.root))
    .filter((name) => /^(license|copying|notice)(\..+)?$/i.test(name))
    .sort((left, right) => left.localeCompare(right))
  if (!licenseFileNames.length) {
    throw new Error(`运行依赖缺少可分发的许可证文件：${record.key}`)
  }

  const licenseTexts = []
  for (const fileName of licenseFileNames) {
    const text = (await readFile(path.join(record.root, fileName), 'utf8')).trim()
    if (!text) throw new Error(`运行依赖的许可证文件为空：${record.key}/${fileName}`)
    licenseTexts.push(`Source file: ${fileName}\n\n${text}`)
  }
  return `${record.name} ${record.version}\nDeclared license: ${record.license}\n\n${licenseTexts.join('\n\n')}`
}

async function createThirdPartyLicenses(metafile) {
  const records = await bundledPackageRecords(metafile)
  const excalidraw = records.find((record) => record.name === '@excalidraw/excalidraw')
  if (!excalidraw || excalidraw.version !== '0.16.4' || excalidraw.license !== 'MIT') {
    throw new Error('无法确认 @excalidraw/excalidraw 0.16.4 的 MIT 许可证声明。')
  }

  const packageNotices = []
  for (const record of records) {
    if (record.name === '@excalidraw/excalidraw') continue
    packageNotices.push(await packageLicenseNotice(record))
  }

  const productionNotice = (
    await readFile(path.join(excalidrawDistDir, excalidrawProductionLicenseName), 'utf8')
  ).trim()
  const vendorNotice = (
    await readFile(
      path.join(excalidrawAssetsDir, `${excalidrawVendorName}.LICENSE.txt`),
      'utf8'
    )
  ).trim()
  if (
    !productionNotice.includes('regenerator-runtime') ||
    !productionNotice.includes('use-sync-external-store') ||
    !vendorNotice.includes('object-assign') ||
    !vendorNotice.includes('pica')
  ) {
    throw new Error('Excalidraw 上游运行分包的许可证声明与预期不一致。')
  }

  const sections = [
    'Nexus Infinite Canvas - Third-Party Notices\n\nGenerated from the packages actually included in the production bundle. Build-only packages are excluded.',
    excalidrawAndFontLicenseNotice.trim(),
    ...packageNotices,
    `Excalidraw prebundled production notices\n\n${productionNotice}`,
    `Excalidraw prebundled runtime license terms\n\n${await excalidrawPrebundledNotice()}`,
    `Excalidraw prebundled vendor notices\n\n${vendorNotice}\n\n` +
      'Local Pica patch: respect pixel view bounds in WebAssembly resize and unsharp masking.',
  ]
  console.log(`第三方许可声明：${records.map((record) => record.key).join(', ')}`)
  return `${sections.join('\n\n============================================================\n\n')}\n`
}

async function patchExcalidrawChineseLocale(destination) {
  const overwriteConfirm = {
    modal: {
      loadFromFile: {
        title: '从文件加载',
        button: '从文件加载',
        description: '从文件加载将<bold>替换现有内容</bold>。<br></br>您可以先通过下方任一选项备份当前绘图。',
      },
    },
  }
  // Keep the pinned Excalidraw 0.16.4 webpack chunk intact outside its locale data.
  const replacements = [
    ['{"labels":{', `{"overwriteConfirm":${JSON.stringify(overwriteConfirm)},"labels":{`],
    [
      '"removeAllElementsFromFrame":"删除画框中的所有元素"',
      '"removeAllElementsFromFrame":"将所有元素移出画框"',
    ],
  ]
  let source = await readFile(destination, 'utf8')
  for (const [original, translated] of replacements) {
    const index = source.indexOf(original)
    if (index === -1 || index !== source.lastIndexOf(original)) {
      throw new Error(`Excalidraw 简体中文资源中的预期词条不唯一：${original}`)
    }
    source = source.replace(original, () => translated)
  }
  await writeFile(destination, source, 'utf8')
}

async function patchExcalidrawPica(destination) {
  // Excalidraw 0.16.4 embeds Pica twice. Bound the WebAssembly copies to the
  // input and output pixels in both copies, including unaligned byte offsets.
  const boundsError = 'throw new RangeError("Pica: pixel view is smaller than its dimensions")'
  const replacements = [
    [
      'resize input',
      'b=v+m.byteLength,y=this.__instance("resize",b),B=new Uint8Array(this.__memory.buffer),E=new Uint32Array(this.__memory.buffer),C=new Uint32Array(e.buffer);return E.set(C),',
      'b=v+m.byteLength,E=r*a*4,C=o*s*4;' +
        `if(e.byteLength<E||l.byteLength<C)${boundsError};` +
        'var y=this.__instance("resize",b),B=new Uint8Array(this.__memory.buffer);' +
        'return B.set(new Uint8Array(e.buffer,e.byteOffset,E)),',
    ],
    [
      'resize output',
      'new Uint32Array(l.buffer).set(new Uint32Array(this.__memory.buffer,0,s*o))',
      'new Uint8Array(l.buffer,l.byteOffset,C).set(B.subarray(0,C))',
    ],
    [
      'unsharp input',
      'm=d+c,w=this.__instance("unsharp_mask",A+s+2*u+c+h,{exp:Math.exp}),_=new Uint32Array(t.buffer);new Uint32Array(this.__memory.buffer).set(_);',
      `m=d+c;if(t.byteLength<A)${boundsError};` +
        'var w=this.__instance("unsharp_mask",A+s+2*u+c+h,{exp:Math.exp}),' +
        '_=new Uint8Array(t.buffer,t.byteOffset,A),B=new Uint8Array(this.__memory.buffer);B.set(_);',
    ],
    [
      'unsharp output',
      '_.set(new Uint32Array(this.__memory.buffer,0,o))',
      '_.set(B.subarray(0,A))',
    ],
  ]
  let source = await readFile(destination, 'utf8')
  for (const [part, original, patched] of replacements) {
    const matches = source.split(original).length - 1
    if (matches !== 2) {
      throw new Error(`Excalidraw Pica ${part} 补丁预期匹配两处，实际匹配 ${matches} 处。`)
    }
    source = source.replaceAll(original, () => patched)
  }
  await writeFile(destination, source, 'utf8')
}

const html = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <meta name="nexus-web-window-transparent" content="true" />
    <title>Nexus UI Web · Infinite Canvas</title>
    <link rel="stylesheet" href="./assets/${styleName}" />
  </head>
  <body>
    <div id="root"></div>
    <script src="./vendor/nexus-file-input-takeover.js"></script>
    <script src="./vendor/nexus-download-takeover.js"></script>
    <script src="./assets/${scriptName}"></script>
  </body>
</html>
`

await rm(stagingDir, { recursive: true, force: true })
await mkdir(path.join(stagingDir, 'assets'), { recursive: true })
await mkdir(path.join(stagingDir, 'vendor'), { recursive: true })

const buildResult = await esbuild.build({
  entryPoints: [path.join(rootDir, 'src/main.jsx')],
  bundle: true,
  format: 'iife',
  target: ['chrome100'],
  supported: {
    'template-literal': false,
  },
  conditions: ['production'],
  define: {
    'process.env.NODE_ENV': '"production"',
  },
  outfile: path.join(stagingDir, `assets/${scriptName}`),
  loader: {
    '.css': 'css',
  },
  minify: true,
  legalComments: 'eof',
  metafile: true,
})

const thirdPartyLicenses = await createThirdPartyLicenses(buildResult.metafile)

for (const relativeName of excalidrawRuntimeNames) {
  const destination = path.join(stagingDir, 'assets/excalidraw-assets', relativeName)
  await mkdir(path.dirname(destination), { recursive: true })
  await cp(path.join(excalidrawAssetsDir, relativeName), destination)
}
await patchExcalidrawChineseLocale(path.join(stagingDir, 'assets/excalidraw-assets', excalidrawChineseLocaleName))
await patchExcalidrawPica(path.join(stagingDir, 'assets/excalidraw-assets', excalidrawVendorName))
for (const fontName of excalidrawFontNames) {
  const destination = path.join(stagingDir, 'assets/dist/excalidraw-assets', fontName)
  await mkdir(path.dirname(destination), { recursive: true })
  await cp(path.join(excalidrawAssetsDir, fontName), destination)
}
await cp(
  path.join(excalidrawDistDir, excalidrawProductionLicenseName),
  path.join(stagingDir, 'assets', excalidrawProductionLicenseName)
)
for (const sdkName of sdkNames) {
  await cp(path.join(sdkDir, sdkName), path.join(stagingDir, 'vendor', sdkName))
}
await writeFile(path.join(stagingDir, htmlName), html, 'utf8')
await writeFile(path.join(stagingDir, 'THIRD_PARTY_LICENSES.txt'), thirdPartyLicenses, 'utf8')

await rm(outDir, { recursive: true, force: true })
await rename(stagingDir, outDir)
