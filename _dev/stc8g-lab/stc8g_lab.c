/* ============================================================================
 * stc8g_lab.c  ——  鲸歌插件「数据处理流水线」压力测试固件
 * ----------------------------------------------------------------------------
 * 目标芯片：STC8G1K08A / STC8G1K17（8051 内核，内置 UART1，可选 UART2）
 * 编译器：  Keil C51（推荐）或 SDCC（-mmcs51）
 * 主频：    11.0592MHz（Keil 工程里设 IRC 24MHz 的话，改 BAUD_RELOAD 计算）
 * 串口：    UART1，115200 8N1（P3.0=RXD, P3.1=TXD）
 *
 * 用途：一条命令测一项能力，覆盖插件侧 20 个测试点（T1~T20）。
 *       所有输出都以 "$" 或 "OK "/"ERR " 开头，方便脚本判断。
 *
 * 命令表（发送时不需要换行；以回车/换行结尾也可）：
 *   V          版本        -> OK VER stc8g-lab v5
 *   A          超短回包    -> OK
 *   C          三行粘连    -> OK C1\r\nOK C2\r\nOK C3\r\n
 *   L          长回包      -> 约 2200 字节（测 600 字符上限 + 落盘）
 *   E0 / E1    回显关/开   -> OK ECHO 0/1（开时把收到的命令原样回显）
 *   X          错误回包    -> ERR ARG
 *   S0 / S2    正常/慢速   -> 慢速模式每条命令延迟 2000ms 才回
 *   F          带 CRC 帧   -> AA 55 08 <data...> <crc16>（小端）
 *   N          负数/定点   -> OK NEG -100 -1336 -1
 *   Q          字段含逗号  -> OK Q "note,with,comma",1,2
 *   P          半包        -> 先发一半，20ms 后发另一半（测残包拼接）
 *   T0 / T1    遥测 10Hz 关/开  -> 每 100ms 一帧 $P,<x>,<y>,<th>\r\n$M,<a>,<b>,<c>\r\n
 *   H0 / H1    高频 100Hz 关/开 -> 每 10ms 一帧 $H,<n>
 *   B          突发        -> 静默 3 秒? 不；立刻连发 500 行 $B,<n>，然后安静
 *   D0 / D1    正常/丢帧   -> D1 时每 10 帧只发 9 帧
 *   G          二进制头    -> 89 50 4E 47 0D 0A 1A 0A + 32 字节（测 BIN + 0x0D0A）
 *   R          随机高熵    -> 256 字节伪随机（测推断失败 -> 原样输出）
 *   Z          全部复位    -> 关掉遥测/高频/慢速/丢帧/回显
 *
 * 说明：
 *   - 用定时器 0 做 1ms 心跳，所有周期任务靠它计时，不阻塞主循环。
 *   - 发送用轮询（TX 忙等），因为数据量小；高频模式请确保波特率够。
 *   - 本文件不依赖任何库，只有 <reg51.h> 或 STC8G 头文件里的 SBUF/SCON/TCON。
 * ==========================================================================*/

#include <reg51.h>
#include <string.h>

/* ---------- 可按你的工程改的宏 ---------- */
#define FOSC_HZ        24000000UL   /* STC8G 默认 IRC 24MHz；用 11.0592M 就改这里 */
#define BAUD           115200UL
/* STC8G 用"定时器1 1T 模式"做波特率：reload = 65536 - FOSC/(4*BAUD) */
#define T1_RELOAD      ((65536UL - (FOSC_HZ / (4UL * BAUD))))

#define LINE_MAX       64           /* 命令行最大长度 */

/* ---------- 全局状态 ---------- */
static volatile unsigned int g_ms = 0;    /* 1ms 计数 */

static unsigned char g_echo = 0;          /* 回显开关 */
static unsigned char g_slow = 0;          /* 慢速模式（每命令延迟 2s） */
static unsigned char g_telem = 0;         /* 10Hz 遥测 */
static unsigned char g_fast = 0;          /* 100Hz 高频 */
static unsigned char g_drop = 0;          /* 丢帧模式 */
static unsigned int  g_counter = 0;       /* 帧计数（用于 $H / $B） */
static unsigned int  g_x = 0;             /* 模拟位置 */
static unsigned int  g_drop_phase = 0;

static char g_line[LINE_MAX];
static unsigned char g_len = 0;

/* ---------- 基础 IO ---------- */
static void uart_init(void)
{
    SCON = 0x50;            /* 模式1，8 位，允许接收 */
    TMOD &= 0x0F;
    TMOD |= 0x20;           /* T1 模式2（8 位自动重装） */
    TH1 = (unsigned char)(T1_RELOAD >> 8);
    TL1 = (unsigned char)(T1_RELOAD & 0xFF);
    AUXR |= 0x40;           /* STC8G: T1 1T 模式（Keil/STC 头文件里才有 AUXR） */
    TR1 = 1;
    TI = 0;
    RI = 0;
}

void timer0_isr(void) interrupt 1
{
    /* 12T 模式 1ms 重装（24MHz/12 = 2MHz，1000 计数 ≈ 0.5ms，这里按 1ms 算） */
    TH0 = (unsigned char)((65536UL - (FOSC_HZ / 12UL / 1000UL)) >> 8);
    TL0 = (unsigned char)((65536UL - (FOSC_HZ / 12UL / 1000UL)) & 0xFF);
    g_ms++;
}

static void timer0_init(void)
{
    TMOD &= 0xF0;
    TMOD |= 0x01;           /* T0 模式1，16 位 */
    TH0 = (unsigned char)((65536UL - (FOSC_HZ / 12UL / 1000UL)) >> 8);
    TL0 = (unsigned char)((65536UL - (FOSC_HZ / 12UL / 1000UL)) & 0xFF);
    ET0 = 1;
    TR0 = 1;
    EA = 1;
}

static void uart_putc(unsigned char c)
{
    while (!TI) { ; }
    TI = 0;
    SBUF = c;
}

static void uart_puts(const char *s)
{
    while (*s) { uart_putc((unsigned char)*s++); }
}

static void uart_puthex(unsigned char b)
{
    const char *h = "0123456789ABCDEF";
    uart_putc((unsigned char)h[(b >> 4) & 0x0F]);
    uart_putc((unsigned char)h[b & 0x0F]);
}

static void uart_putu(unsigned int v)
{
    char buf[6];
    unsigned char i = 0;
    if (v == 0) { uart_putc('0'); return; }
    while (v && i < 5) { buf[i++] = (char)('0' + (v % 10)); v /= 10; }
    while (i) { uart_putc((unsigned char)buf[--i]); }
}

static void uart_puti(int v)
{
    if (v < 0) { uart_putc('-'); v = -v; }
    uart_putu((unsigned int)v);
}

static void uart_crlf(void) { uart_putc('\r'); uart_putc('\n'); }

static void delay_ms(unsigned int ms)
{
    unsigned int t = g_ms;
    while ((unsigned int)(g_ms - t) < ms) { ; }
}

/* ---------- CRC16（Modbus 多项式，小端输出） ---------- */
static unsigned int crc16(const unsigned char *p, unsigned char n)
{
    unsigned int crc = 0xFFFF;
    unsigned char i, j;
    for (i = 0; i < n; i++) {
        crc ^= p[i];
        for (j = 0; j < 8; j++) {
            if (crc & 1) { crc = (crc >> 1) ^ 0xA001; }
            else { crc >>= 1; }
        }
    }
    return crc;
}

/* ---------- 各测试项 ---------- */

static void t_version(void)   { uart_puts("OK VER stc8g-lab v5"); uart_crlf(); }
static void t_short(void)     { uart_puts("OK"); uart_crlf(); }
static void t_clump(void)     { uart_puts("OK C1\r\nOK C2\r\nOK C3\r\n"); }
static void t_error(void)     { uart_puts("ERR ARG"); uart_crlf(); }
static void t_negs(void)      { uart_puts("OK NEG -100 -1336 -1"); uart_crlf(); }
static void t_comma(void)     { uart_puts("OK Q \"note,with,comma\",1,2"); uart_crlf(); }

/* T4：约 2200 字节的长回包 */
static void t_long(void)
{
    unsigned int i;
    uart_puts("OK LONG BEGIN\r\n");
    for (i = 0; i < 40; i++) {
        uart_puts("$L,");
        uart_putu(i);
        uart_puts(",0123456789ABCDEF,0123456789ABCDEF,0123456789ABCDEF\r\n");
    }
    uart_puts("OK LONG END\r\n");
}

/* T8：带 CRC 的二进制帧（AA 55 08 + 8 字节数据 + CRC16 小端） */
static void t_crcframe(void)
{
    unsigned char buf[8];
    unsigned int crc;
    unsigned char i;
    for (i = 0; i < 8; i++) { buf[i] = (unsigned char)(i * 17 + g_counter); }
    crc = crc16(buf, 8);
    uart_putc(0xAA); uart_putc(0x55); uart_putc(0x08);
    for (i = 0; i < 8; i++) { uart_putc(buf[i]); }
    uart_putc((unsigned char)(crc & 0xFF));
    uart_putc((unsigned char)(crc >> 8));
    uart_crlf();
}

/* T12：长度前缀帧（1 字节长度 + payload） */
static void t_lenprefix(void)
{
    const char *p = "$LP,hello";
    unsigned char n = (unsigned char)strlen(p);
    uart_putc(n);
    uart_puts(p);
    uart_crlf();
}

/* T17：半包（先发一半，20ms 后发另一半） */
static void t_half(void)
{
    uart_puts("OK HALF ");
    delay_ms(20);
    uart_puts("SECOND-HALF");
    uart_crlf();
}

/* T18：PNG 头 + 32 字节（内含 0x0D 0x0A） */
static void t_png(void)
{
    unsigned char i;
    uart_putc(0x89); uart_putc(0x50); uart_putc(0x4E); uart_putc(0x47);
    uart_putc(0x0D); uart_putc(0x0A); uart_putc(0x1A); uart_putc(0x0A);
    for (i = 0; i < 32; i++) {
        uart_putc((unsigned char)(0x20 + (i % 60)));   /* 可打印，但夹着 0D0A */
        if (i == 15) { uart_putc(0x0D); uart_putc(0x0A); }
    }
    uart_crlf();
}

/* T20：256 字节伪随机（高熵） */
static void t_random(void)
{
    unsigned int seed = 0x1234 + g_counter;
    unsigned int i;
    for (i = 0; i < 256; i++) {
        seed = seed * 1103515245UL + 12345UL;
        uart_putc((unsigned char)((seed >> 16) & 0xFF));
    }
    uart_crlf();
}

/* T15：突发 500 行 */
static void t_burst(void)
{
    unsigned int i;
    for (i = 0; i < 500; i++) {
        uart_puts("$B,");
        uart_putu(i);
        uart_puts(",");
        uart_putu((unsigned int)(i * 3));
        uart_crlf();
    }
}

/* 10Hz 遥测：$P / $M 各一条；D1 时每 10 帧跳 1 帧 */
static void tick_telem(void)
{
    g_counter++;
    g_x += 7;                     /* 模拟小车前进 */
    if (g_drop) {
        g_drop_phase++;
        if ((g_drop_phase % 10) == 0) { return; }   /* 丢 1/10 */
    }
    uart_puts("$P,");
    uart_putu(g_x);
    uart_puts(",0,-1");
    uart_crlf();
    uart_puts("$M,-1,15,");
    uart_puti(-1336 + (int)(g_x % 60));
    uart_crlf();
}

/* 100Hz 高频 */
static void tick_fast(void)
{
    uart_puts("$H,");
    uart_putu(g_counter);
    uart_crlf();
}

/* ---------- 命令解析 ---------- */
static void handle_line(char *s)
{
    unsigned char n = (unsigned char)strlen(s);

    if (g_echo) { uart_puts(s); uart_crlf(); }

    if (g_slow) { delay_ms(2000); }

    if (s[0] == 'V' && n == 1) { t_version(); return; }
    if (s[0] == 'A' && n == 1) { t_short(); return; }
    if (s[0] == 'C' && n == 1) { t_clump(); return; }
    if (s[0] == 'L' && n == 1) { t_long(); return; }
    if (s[0] == 'X' && n == 1) { t_error(); return; }
    if (s[0] == 'N' && n == 1) { t_negs(); return; }
    if (s[0] == 'Q' && n == 1) { t_comma(); return; }
    if (s[0] == 'F' && n == 1) { t_crcframe(); return; }
    if (s[0] == 'K' && n == 1) { t_lenprefix(); return; }
    if (s[0] == 'P' && n == 1) { t_half(); return; }
    if (s[0] == 'G' && n == 1) { t_png(); return; }
    if (s[0] == 'R' && n == 1) { t_random(); return; }
    if (s[0] == 'B' && n == 1) { t_burst(); return; }
    if (s[0] == 'Z' && n == 1) {
        g_echo = 0; g_slow = 0; g_telem = 0; g_fast = 0; g_drop = 0;
        uart_puts("OK RESET"); uart_crlf(); return;
    }
    if (n == 2) {
        if (!strcmp(s, "E0")) { g_echo = 0; uart_puts("OK ECHO 0"); uart_crlf(); return; }
        if (!strcmp(s, "E1")) { g_echo = 1; uart_puts("OK ECHO 1"); uart_crlf(); return; }
        if (!strcmp(s, "S0")) { g_slow = 0; uart_puts("OK SLOW 0"); uart_crlf(); return; }
        if (!strcmp(s, "S2")) { g_slow = 1; uart_puts("OK SLOW 1"); uart_crlf(); return; }
        if (!strcmp(s, "T0")) { g_telem = 0; uart_puts("OK TELEM 0"); uart_crlf(); return; }
        if (!strcmp(s, "T1")) { g_telem = 1; uart_puts("OK TELEM 1"); uart_crlf(); return; }
        if (!strcmp(s, "H0")) { g_fast = 0; uart_puts("OK FAST 0"); uart_crlf(); return; }
        if (!strcmp(s, "H1")) { g_fast = 1; uart_puts("OK FAST 1"); uart_crlf(); return; }
        if (!strcmp(s, "D0")) { g_drop = 0; uart_puts("OK DROP 0"); uart_crlf(); return; }
        if (!strcmp(s, "D1")) { g_drop = 1; uart_puts("OK DROP 1"); uart_crlf(); return; }
    }
    uart_puts("ERR CMD"); uart_crlf();
}

/* ---------- 主循环 ---------- */
void main(void)
{
    unsigned int last_telem = 0;
    unsigned int last_fast = 0;

    uart_init();
    timer0_init();
    EA = 1;

    uart_puts("\r\nOK BOOT stc8g-lab v5\r\n");

    for (;;) {
        /* 收命令 */
        if (RI) {
            char c;
            RI = 0;
            c = (char)SBUF;
            if (c == '\r' || c == '\n') {
                if (g_len > 0) {
                    g_line[g_len] = 0;
                    g_len = 0;
                    handle_line(g_line);
                }
            } else if (g_len < (LINE_MAX - 1)) {
                g_line[g_len++] = c;
            }
        }

        /* 10Hz 遥测 */
        if (g_telem && (unsigned int)(g_ms - last_telem) >= 100) {
            last_telem = g_ms;
            tick_telem();
        }
        /* 100Hz 高频 */
        if (g_fast && (unsigned int)(g_ms - last_fast) >= 10) {
            last_fast = g_ms;
            g_counter++;
            tick_fast();
        }
    }
}
