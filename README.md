# ch57x-macropad-win

Configurador **local e sem dependências** para mini teclados macro USB baseados no chip CH57x (os "macropads" de 1 a 15 teclas vendidos no AliExpress, com ou sem knob). É uma alternativa ao software "MINI KEYBOARD" dos fabricantes, que é um executável sem assinatura.

- Um único arquivo Python ([macropad.py](macropad.py)), fácil de auditar
- Usa só a biblioteca padrão do Python e as APIs de HID do próprio Windows (`hid.dll`, `setupapi.dll`)
- Não instala driver, não acessa a internet e não fica rodando em segundo plano
- A configuração fica gravada **no teclado**: depois de gravar, ele funciona em qualquer PC sem programa nenhum

## Dispositivos suportados

| VID:PID | Protocolo | Status |
|---|---|---|
| `514c:8851` | 884x | testado (macropad de 2 teclas, "energy fort"/SIKAI) |
| `1189:8840`, `1189:8842`, `1189:8850` | 884x | suportado pelo protocolo, não testado aqui |
| `1189:8890` | 8890 | suportado pelo protocolo, não testado aqui |

Para descobrir o seu: `python macropad.py list`.

## Requisitos

- Windows 10/11
- Python 3.8+

## Uso

```powershell
python macropad.py list                          # encontra o teclado
python macropad.py upload config.json --dry-run  # mostra os bytes, sem enviar
python macropad.py upload config.json            # grava no teclado
python macropad.py led 0 "backlight blue"        # muda o LED da camada 0
python macropad.py selftest                      # confere a geração de bytes
```

Feche o software do fabricante antes de usar.

## Configuração

```json
{
  "layers": [
    { "buttons": ["ctrl-shift-m", "win-shift-s"] },
    { "buttons": ["play", "mute"] }
  ],
  "led": { "layer": 0, "mode": "backlight blue" }
}
```

Cada item de `buttons` é uma tecla, na ordem física (use `null` para não alterar). São até 3 camadas.

> **Camadas:** os modelos maiores trocam de camada por um botão na lateral. O modelo de 2 teclas (`514c:8851`) **não tem esse botão**, então use só a primeira camada nele.

| Tipo | Exemplos |
|---|---|
| Tecla / combinação | `"a"`, `"f13"`, `"ctrl-c"`, `"win-shift-s"`, `"win"` |
| Sequência | `"ctrl-a,ctrl-c"` (até 18 passos; 5 no modelo 8890) |
| Mídia | `play`, `next`, `prev`, `stop`, `mute`, `volumeup`, `volumedown`, `calculator`, `screenlock`, `brightnessup`, `brightnessdown` |
| Mouse | `"click:left"`, `"click:left+right"`, `"wheel:3"`, `"wheel:-3"` |

Modificadores: `ctrl`, `shift`, `alt`, `win` (e `rctrl`, `rshift`, `ralt`, `rwin`).
Teclas especiais: `enter`, `esc`, `tab`, `space`, `backspace`, `delete`, `home`, `end`, `pageup`, `pagedown`, setas (`up`, `down`, `left`, `right`), `printscreen`, `f1` a `f24`, `numpad0` a `numpad9` etc.

Modos de LED (protocolo 884x): `off`, `backlight <cor>`, `shock <cor>`, `shock2 <cor>`, `press <cor>`.
Cores: `red`, `orange`, `yellow`, `green`, `cyan`, `blue`, `purple` (e `white` só em `backlight`).

### Dica: F13–F24 + AutoHotkey

Mapeie uma tecla para `f13`, uma tecla que não existe nos teclados comuns, e use o AutoHotkey para fazer o que quiser com ela:

```ahk
F13::Run "C:\Program Files\Microsoft VS Code\Code.exe"
```

## Créditos

O protocolo foi extraído do [ch57x-keyboard-tool](https://github.com/kriomant/ch57x-keyboard-tool), de Mikhail Trishchenkov (licença MIT). Este projeto é uma reimplementação em Python que fala direto com o HID do Windows, sem libusb/UsbDk.

## Licença

MIT. Veja [LICENSE](LICENSE).
