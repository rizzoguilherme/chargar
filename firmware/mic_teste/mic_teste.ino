// MIC TESTE: confere um INMP441 ANTES de soldar. Nao liga rele, nao usa Wi-Fi nem teclado USB.
// Mesma pinagem do palmas_esp32: SCK->7, WS->16, SD->5 | VDD->3V3 (NUNCA 5 V) | GND | L/R->GND | LED GPIO 48.
// Placa e menu iguais aos do palmas (ESP32S3 Dev Module). Serial 115200 na porta nativa.
// Le OS DOIS canais (E/D): assim o teste acusa L/R ligado errado em vez de parecer microfone morto.
// LED: azul = aquecendo | vermelho = sem sinal | amarelo = vivo, bata palma | verde = respondeu ao som.
#include <ESP_I2S.h>

const int PIN_SCK = 7, PIN_WS = 16, PIN_SD = 5, PIN_LED = 48;
const int QUADROS = 512;                 // 32 ms a 16 kHz
const int LEITURAS_POR_JANELA = 8;       // ~256 ms por linha impressa
const double FUNDO_ESCALA = 8388608.0;   // 2^23: amostra de 24 bits
const double RMS_VIVO = 50.0;            // INMP441 vivo tem ruido proprio >= ~200 (-87 dBFS)
const double RMS_ALEATORIO = 3000000.0;  // -9 dBFS parado = SD solto captando lixo
const double SALTO_SOM_DB = 15.0;        // palma/voz precisa subir isso acima do fundo

I2SClass i2s;
int32_t buf[QUADROS * 2];
int janelas = 0;
double fundoDb = 0;
bool somOk = false;

void led(int r, int g, int b) { neopixelWrite(PIN_LED, r, g, b); }

double paraDb(double rms) { return rms < 1 ? -120.0 : 20.0 * log10(rms / FUNDO_ESCALA); }

void barra(double db) {
  int n = (int)((db + 90.0) * 30.0 / 70.0);   // -90..-20 dBFS -> 0..30
  if (n < 0) n = 0;
  if (n > 30) n = 30;
  Serial.print('|');
  for (int i = 0; i < 30; i++) Serial.print(i < n ? '#' : ' ');
  Serial.print('|');
}

void setup() {
  Serial.begin(115200);
  led(0, 0, 40);
  delay(1500);
  Serial.println("\nMIC TESTE | VDD 3V3, GND, L/R GND, SCK 7, WS 16, SD 5");
  i2s.setPins(PIN_SCK, PIN_WS, -1, PIN_SD);
  if (!i2s.begin(I2S_MODE_STD, 16000, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO)) {
    Serial.println("FALHA ao iniciar I2S (nao e o microfone: confira a placa/pinos)");
    led(40, 0, 0);
    while (true) delay(1000);
  }
  Serial.println("Aguarde 3 s em silencio; depois bata palma ou fale perto.");
}

void loop() {
  double soma[2] = {0, 0}, soma2[2] = {0, 0};
  long zeros = 0, total = 0;
  for (int k = 0; k < LEITURAS_POR_JANELA; k++) {
    size_t n = i2s.readBytes((char*)buf, sizeof(buf));
    int quadros = n / 8;
    for (int i = 0; i < quadros * 2; i++) {
      double s = (double)(buf[i] >> 8);
      int c = i & 1;
      soma[c] += s;
      soma2[c] += s * s;
      if (buf[i] == 0) zeros++;
      total++;
    }
  }
  if (total < 2) { Serial.println("sem leitura do I2S (clock nao sai)"); return; }
  double m = total / 2.0, rms[2], db[2];
  for (int c = 0; c < 2; c++) {
    double var = soma2[c] / m - (soma[c] / m) * (soma[c] / m);   // tira o DC
    rms[c] = var > 0 ? sqrt(var) : 0;
    db[c] = paraDb(rms[c]);
  }
  janelas++;
  if (janelas < 4) return;   // ~1 s de partida do microfone

  const char* estado;
  bool vivoE = rms[0] >= RMS_VIVO, vivoD = rms[1] >= RMS_VIVO;
  double ativoDb = db[0] > db[1] ? db[0] : db[1];
  if (zeros == total) {
    estado = "SEM DADO (tudo zero): confira SD->5, SCK->7, WS->16 e VDD 3V3";
    led(40, 0, 0);
  } else if (rms[0] > RMS_ALEATORIO || rms[1] > RMS_ALEATORIO) {
    estado = "RUIDO ALEATORIO: SD solto ou mau contato";
    led(40, 0, 0);
  } else if (!vivoE && !vivoD) {
    estado = "TRAVADO (sem ruido proprio): microfone morto ou SD preso em nivel fixo";
    led(40, 0, 0);
  } else {
    estado = vivoE && vivoD ? "vivo (E e D): L/R solto? ligue L/R ao GND"
             : vivoE        ? "vivo (canal E, correto p/ L/R no GND)"
                            : "vivo (canal D): L/R esta no 3V3; o firmware v6 le o E, ligue L/R ao GND";
    if (janelas < 12) {                       // janelas 4..11: mede o fundo em silencio
      fundoDb = janelas == 4 ? ativoDb : (fundoDb + ativoDb) / 2;
      led(30, 20, 0);
    } else if (ativoDb >= fundoDb + SALTO_SOM_DB) {
      somOk = true;
    }
    led(somOk ? 0 : 30, somOk ? 40 : 20, 0);
  }
  Serial.print("E "); Serial.print(db[0], 1); Serial.print(" dB "); barra(db[0]);
  Serial.print(" D "); Serial.print(db[1], 1); Serial.print(" dB  ");
  Serial.print(estado);
  if (somOk) Serial.print("  >>> SOM OK: microfone respondeu <<<");
  Serial.println();
}
