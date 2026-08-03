# USDT-USD

빗썸 USDT/KRW 최종체결가에서 실제 USD/KRW 환율을 뺀 갭을 1분마다 콘솔에 찍고 텔레그램으로 보낸다.

```
[2026-08-03 11:32:03]
USD  : 1,427.90 (하나은행)
USDT : 1,426.00
Gap  : -1.90
```

## 실행

```bash
cd /Users/rocketman/Documents/USDT-USD && ~/venv/bin/python main.py
```

한 번만 돌려보려면 `--once` 를 붙인다.

```bash
cd /Users/rocketman/Documents/USDT-USD && ~/venv/bin/python main.py --once
```

`~/venv` (Python 3.11.11, aiohttp 3.10.11) 로 돌린다. 시스템 기본 `python3` 는 3.14 인데
aiohttp 가 없어서 즉시 실패한다.

## 텔레그램 설정

`.env` 두 줄을 채우면 그 시점부터 전송이 시작된다. **비어 있어도 프로그램은 정상 동작하고**
콘솔 출력만 나온다 (`Telegram credentials not set; skipping alert:` 경고 후 계속 진행).

```
TELEGRAM_TOKEN=
TELEGRAM_CHAT_ID=
```

토큰은 @BotFather 에서 발급하고, `.env` 는 `.gitignore` 에 들어 있다. `config.py` 에 직접
적지 않는다.

## USD/KRW 소스

단일 소스로는 24시간이 커버되지 않아서 3단계로 내려간다.

| 순위 | 소스 | 비고 |
|---|---|---|
| 1 | **하나은행 매매기준율** (네이버페이 증권) | 국내 김프 계산 표준. 고시 시간에만 갱신 (약 2회/분) |
| 2 | **Pyth `FX.USD/KRW`** | 오프쇼어 현물, 24×5. 하나은행 고시가 멈추면 자동 전환 |
| 3 | **Yahoo `KRW=X`** | 위 둘이 모두 죽었을 때만. 429 가 잦아 실패해도 무해하게 넘어감 |
| 4 | 마지막 유효값 + `STALE` | 여러 소스의 정지값 중 publish 시각이 가장 최근인 것 |

한국투자증권 KIS 오픈API 에는 현물 환율 엔드포인트가 없다 (달러선물만 있고 계좌·appkey 필요,
09:00\~15:45 만 거래). IG 는 API 키 발급에 라이브 계좌가 필요하다. 그래서 둘 다 쓰지 않는다.

### 정지 판정은 이중으로 한다

하나은행 호가는 `marketStatus == "OPEN"` 과 publish 시각 age **둘 다** 통과해야 채택된다
(`fx_packages/usd_krw.py` 의 `_is_usable`). 어느 한쪽만 믿지 않는 이유:

- 네이버가 `marketStatus` 를 잘못 보고해도 (고시가 멈췄는데 계속 `OPEN` 을 반환하는 경우)
  age 검사가 걸러낸다. 실제로 `marketStatus=OPEN` + 3시간 정지된 값을 넣고 돌려보면
  하나은행이 탈락하고 신선한 Pyth 가 채택되는 것을 확인했다.
- 반대로 age 만 보면, 고시가 끝났는데 타임스탬프만 갱신되는 응답에 속을 수 있다.

Pyth·Yahoo 는 `marketStatus` 에 해당하는 필드가 없어 age 검사만 적용된다.

### 시간대별 동작 (KST)

| 시간 | 소스 |
|---|---|
| 평일 08:00\~저녁 | 하나은행 |
| 평일 저녁\~06:00 | Pyth |
| 매일 06:00\~07:00 | 공백 → `STALE` (NY 17\~18시 FX 일일 휴장) |
| 평일 07:00\~08:00 | Pyth |
| 토 06:00 \~ 월 07:00 | 공백 → `STALE` (FX 주말 휴장) |

공백 구간은 USD/KRW 시장 자체가 닫혀 있는 시간이라 어떤 소스를 붙여도 진짜 값이 없다.
겨울(EST)엔 1시간씩 밀리는데, 시각 하드코딩이 아니라 publish 시각 age 기반이라 자동 적응한다.

`STALE` 중에도 USDT 는 24시간 거래되므로 Gap 은 계속 움직인다. 다만 그 변동은 **USDT 쪽
움직임만 반영**한 것이고 환율은 고정이다.

> Pyth Hermes 는 장 마감 시 에러를 내지 않고 정지된 가격을 그대로 반환한다 (마감된 AAPL 피드가
> age 1140시간짜리 값을 정상 응답으로 돌려주는 것을 확인했다). `STALE_AFTER_SECONDS` age 검사가
> 낡은 값을 신선한 값으로 착각하는 것을 막는다.

## Yahoo 교차검증

Yahoo 는 **평균 입력이 아니라 교차검증용**이다. Pyth 가 채택된 상태일 때 15분에 한 번만 불러
비교하고, 괴리가 `YAHOO_DIVERGENCE_THRESHOLD` (기본 3.0원) 를 넘으면 태그만 붙인다.

```
USD  : 1,427.85 (Pyth, Yahoo괴리 5.2)
```

**값 자체는 Pyth 그대로**이고 Gap 도 달라지지 않는다. 평균을 내지 않는 이유:

- 실측상 Yahoo 가 Pyth 보다 노이즈가 크다 — Pyth 는 7초간 0.01원 움직인 반면
  Yahoo 는 21초간 0.34원 튀었다. 평균을 내면 깨끗한 시계열에 노이즈를 주입하게 된다.
- Yahoo 가 간헐적으로만 붙어서 `(Pyth+Yahoo)/2` ↔ `Pyth 단독` 전환마다 시장과 무관한
  0.1원짜리 가짜 점프가 Gap 에 섞인다.
- 두 소스 모두 같은 오프쇼어 인터뱅크 시장에서 파생되므로 독립 오차 가정이 성립하지 않아
  평균의 분산 감소 효과도 기대하기 어렵다.

15분 간격인 이유는 매분 부르면 429 제한을 태워서 정작 폴백이 필요할 때 실패하기 때문이다.
오라클 피드 이상은 한 틱짜리 잡음이 아니라 지속되는 현상이라 15분 간격으로도 충분히 잡힌다.

## 설정 (`config.py`)

| 상수 | 기본값 | 설명 |
|---|---|---|
| `SLEEP_INTERVAL` | 60 | 폴링 간격(초) |
| `STALE_AFTER_SECONDS` | 600 | 이보다 오래된 호가는 정지로 보고 다음 소스로 |
| `YAHOO_CHECK_INTERVAL` | 900 | 교차검증 주기(초) |
| `YAHOO_DIVERGENCE_THRESHOLD` | 3.0 | 이 이상 벌어지면 태그 |
| `MAX_RETRIES` / `RETRY_DELAY` | 5 / 1 | 지수 백오프 재시도 |

## 알림 정책

**1분마다 무조건 전송** (하루 1,440건). 스로틀·중복제거 없음.
조용하게 만들고 싶으면 `USDT-Arbitrage-Alert/premium_checker.py` 의 임계값 edge-trigger
방식을 가져오면 된다.

## 구조

```
main.py                     1분 루프 · 메시지 포맷 · print + telegram
config.py                   .env 로딩 + 상수
telegram_alert.py           전송 (429 Retry-After, 401 토큰 지문 로깅)
bithumb_packages/
  bithumb_api.py            /v1/ticker 의 trade_price
fx_packages/
  naver_fx.py               하나은행 매매기준율
  pyth_fx.py                FX.USD/KRW
  yahoo_fx.py               KRW=X (단발 호출, 실패 허용)
  usd_krw.py                소스 선택 · 정지 판정 · 교차검증
```

콘솔과 텔레그램에는 **같은 문자열**이 나간다.
