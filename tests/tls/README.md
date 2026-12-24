# 테스트 전용 인증서

`tests/test_updater.py`가 로컬 HTTPS 서버로 인증서 검증을 확인할 때만 쓴다. 앱에는 들어가지 않고, 실제 서비스에도 쓰지 않는다.

- `ca.pem`: 테스트용 인증 기관(서명 키는 버렸다)
- `localhost.pem`: 위 기관이 서명한 `localhost` 인증서와 키(2126년까지)
- `expired.pem`: 같은 키로 만든 기한 지난(2020~2021년) `localhost` 인증서

테스트를 위해 라이브러리를 더하면 `requirements.lock`이 바뀌어 모든 사용자의 자동 업데이트가 막히므로, 미리 만든 파일을 둔다.
