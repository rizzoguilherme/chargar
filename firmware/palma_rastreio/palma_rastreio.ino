// PALMA RASTREIO: mede cada estalo com a MESMA matematica do palmas_esp32 v6 (pico, subida, dur, agudos).
// So imprime quando ha evento (sem fluxo continuo). Sem Wi-Fi, sem rele, sem teclado USB.
// Pinos: SCK->7, WS->16, SD->5. Limiar de registro mais baixo que o de producao, para ver tambem o que seria ignorado.
// Veredito = regras de producao (LIMIAR 2500000, SUBIDA_MIN 5, dur 40..120 ms, AGUDOS_MIN 30).
#include <ESP_I2S.h>

const int PIN_SCK = 7, PIN_WS = 16, PIN_SD = 5, PIN_LED = 48;
const long LIMIAR_REG = 300000;           // registra a partir daqui
const long LIMIAR = 2500000;
const int SUBIDA_MIN = 5;
const unsigned long DUR_MIN_MS = 40, DUR_MAX_MS = 120;
const int AGUDOS_MIN = 30;
const int N_HIST = 12;
long hist[N_HIST];
int iHist = 0;

I2SClass i2s;
void led(int r, int g, int b) { neopixelWrite(PIN_LED, r, g, b); }

long lerBloco(long &agudos) {
  static int32_t buf[256];
  size_t n = i2s.readBytes((char*)buf, sizeof(buf));
  int pares = n / 8;
  if (pares < 2) { agudos = 0; return 0; }
  static long v[128];
  long long soma = 0;
  for (int i = 0; i < pares; i++) { v[i] = buf[2 * i] >> 8; soma += v[i]; }
  long media = soma / pares;
  long pico = 0;
  long long sAbs = 0, sDif = 0;
  for (int i = 0; i < pares; i++) {
    v[i] -= media;
    long a = v[i] < 0 ? -v[i] : v[i];
    if (a > pico) pico = a;
    sAbs += a;
    if (i > 0) { long d = v[i] - v[i - 1]; sDif += d < 0 ? -d : d; }
  }
  agudos = sAbs > 0 ? (long)((sDif * 50) / sAbs) : 0;
  return pico;
}

long maxHist() {
  long m = 1;
  for (int i = 0; i < N_HIST; i++) if (hist[i] > m) m = hist[i];
  return m;
}

bool emEstalo = false;
unsigned long t0 = 0, tBoot = 0;
long picoMax = 0, agudosPico = 0, subida = 0;
int baixos = 0, n = 0;

void setup() {
  Serial.begin(115200);
  led(0, 0, 40);
  delay(1500);
  i2s.setPins(PIN_SCK, PIN_WS, -1, PIN_SD);
  if (!i2s.begin(I2S_MODE_STD, 16000, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO)) {
    Serial.println("FALHA I2S");
    led(40, 0, 0);
    while (true) delay(1000);
  }
  tBoot = millis();
  Serial.println("RASTREIO pronto (registra pico>300000; producao exige >2500000). Aguarde o LED ficar amarelo.");
}

void loop() {
  long ag;
  long p = lerBloco(ag);
  unsigned long agora = millis();
  if (agora < tBoot + 1500) {
    for (int i = 0; i < N_HIST; i++) hist[i] = p;
    return;
  }
  led(30, 20, 0);
  if (!emEstalo) {
    if (p > LIMIAR_REG) {
      emEstalo = true;
      t0 = agora;
      picoMax = p;
      agudosPico = ag;
      subida = p / maxHist();
      baixos = 0;
    } else {
      hist[iHist] = p;
      iHist = (iHist + 1) % N_HIST;
    }
  } else {
    if (p > picoMax) { picoMax = p; agudosPico = ag; }
    if (p < picoMax / 4) baixos++; else baixos = 0;
    bool longo = (agora - t0) > 600;
    if (baixos >= 2 || longo) {
      unsigned long dur = agora - t0;
      const char* v = "PALMA";
      if (longo) v = "rejeitado (longo)";
      else if (picoMax <= LIMIAR) v = "ignorado (pico baixo)";
      else if (subida < SUBIDA_MIN) v = "rejeitado (subida)";
      else if (dur < DUR_MIN_MS || dur > DUR_MAX_MS) v = "rejeitado (duracao)";
      else if (agudosPico < AGUDOS_MIN) v = "rejeitado (grave)";
      Serial.printf("#%d pico=%ld subida=%ldx dur=%lums agudos=%ld -> %s\n", ++n, picoMax, subida, dur, agudosPico, v);
      led(0, 40, 0);
      emEstalo = false;
      for (int i = 0; i < N_HIST; i++) hist[i] = p;
    }
  }
}
