// USB ESTADO: mede o que o USB da placa enxerga quando o PC liga, suspende e desliga.
// Objetivo: saber se da para detectar "PC ligado/desligado" SEM Wi-Fi (usb montado / suspenso).
// Placa/menu iguais ao palmas: ESP32S3 Dev Module, USB Mode TinyUSB (USB-OTG), USB CDC On Boot Enabled.
// A placa tem de ficar ALIMENTADA a parte (porta UART na parede) para sobreviver ao PC desligado.
// LED: verde = montado e ativo | amarelo = montado e suspenso | vermelho = nao montado | azul = partida.
// Historico das mudancas fica em RAM e e impresso quando o monitor serial conecta (e a cada 5 s).
#include <USB.h>
#include <USBHIDKeyboard.h>
#include "tusb.h"

const int PIN_LED = 48;
USBHIDKeyboard Keyboard;

struct Reg { unsigned long t; uint8_t montado, suspenso; };
Reg reg[80];
int nReg = 0;
uint8_t ultM = 255, ultS = 255;
bool serialAntes = false;
unsigned long tFala = 0;

void led(int r, int g, int b) { neopixelWrite(PIN_LED, r, g, b); }

void historico() {
  Serial.println("--- HISTORICO (segundos desde o boot da placa) ---");
  for (int i = 0; i < nReg; i++) {
    Serial.printf("%6lu s  montado=%d suspenso=%d\n", reg[i].t / 1000, reg[i].montado, reg[i].suspenso);
  }
  Serial.println("--- fim ---");
}

void setup() {
  led(0, 0, 40);
  Serial.begin(115200);
  Keyboard.begin();
  USB.begin();
}

void loop() {
  uint8_t m = tud_mounted() ? 1 : 0, s = tud_suspended() ? 1 : 0;
  if ((m != ultM || s != ultS) && nReg < 80) {
    reg[nReg++] = {millis(), m, s};
    ultM = m; ultS = s;
  }
  if (m && !s) led(0, 40, 0);
  else if (m && s) led(30, 20, 0);
  else led(40, 0, 0);

  bool conectado = Serial;
  if (conectado && (!serialAntes || millis() - tFala > 5000)) {
    historico();
    Serial.printf("agora: %lu s montado=%d suspenso=%d\n", millis() / 1000, m, s);
    tFala = millis();
  }
  serialAntes = conectado;
  delay(200);
}
