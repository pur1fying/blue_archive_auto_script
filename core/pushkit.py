import json
from urllib.parse import urlsplit

import requests

from core.utils import Logger
from core.config.generated_user_config import Config
serverchan_url = 'https://sctapi.ftqq.com/{KEY}.send'

headers = {
    "Content-type": "application/json"
}


def push(logger: Logger, config: Config, error: str = None):
    data = {}
    if error and config.push_after_error:
        data['title'] = "Baas Error"
        data['desp'] = error

    if not error and config.push_after_completion:
        data['title'] = "Baas Completed"
        data['desp'] = "all activities finished"

    if data:
        if config.push_json != '':
            push_json(logger, config.push_json, data)
        if config.push_serverchan != '':
            push_serverchan(logger, serverchan_url.format(KEY=config.push_serverchan), data)
        if config.push_feishu != '':
            push_feishu(logger, config.push_feishu, data)
        if config.push_wecom != '':
            push_wecom(logger, config.push_wecom, data)
        if config.push_gotify_url and config.push_gotify_token:
            push_gotify(logger, config.push_gotify_url, config.push_gotify_token, data)
        if (
            config.push_telegram_bot_token != ''
            and config.push_telegram_chat_id != ''
        ):
            push_telegram(
                logger,
                config.push_telegram_bot_token,
                config.push_telegram_chat_id,
                data,
                config.push_telegram_proxy,
                config.push_telegram_api
        )


def push_json(logger: Logger, url: str, data: dict):
    try:
        if requests.post(url, data=json.dumps(data), headers=headers).status_code == 200:
            logger.info("push success")
        else:
            raise Exception("push failed")
    except Exception as e:
        logger.error(e)


def push_serverchan(logger: Logger, url: str, data: dict):
    try:
        if requests.post(url, data=json.dumps(data), headers=headers).status_code == 200:
            logger.info("[ Server Chan ] push success")
        else:
            raise Exception("[ Server chan ] push failed")
    except Exception as e:
        logger.error("[ Server Chan ] push error : " + e.__str__())


def push_feishu(logger: Logger, webhook_url: str, data: dict):
    feishu_data = {
        "msg_type": "text",
        "content": {
            "text": f"{data['title']}\n{data['desp']}"
        }
    }
    try:
        resp = requests.post(
            webhook_url,
            json=feishu_data,
            headers={"Content-Type": "application/json"}
        )
        if resp.status_code == 200:
            result = resp.json()
            if result.get("code") == 0:
                logger.info("[ Feishu ] push success")
            else:
                logger.error(f"[ Feishu ] push failed: {result.get('msg', 'unknown error')}")
        else:
            logger.error(f"[ Feishu ] push HTTP error: {resp.status_code}")
    except Exception as e:
        logger.error(f"[ Feishu ] push exception: {type(e).__name__}; webhook=**")


def push_wecom(logger: Logger, webhook_url: str, data: dict):
    wecom_data = {
        "msgtype": "text",
        "text": {
            "content": f"{data['title']}\n{data['desp']}"
        }
    }
    try:
        resp = requests.post(
            webhook_url,
            json=wecom_data,
            headers={"Content-Type": "application/json"}
        )
        if resp.status_code == 200:
            result = resp.json()
            if result.get("errcode") == 0:
                logger.info("[ WeCom ] push success")
            else:
                logger.error(f"[ WeCom ] push failed: {result.get('errmsg', 'unknown error')}")
        else:
            logger.error(f"[ WeCom ] push HTTP error: {resp.status_code}")
    except Exception as e:
        logger.error(f"[ WeCom ] push exception: {type(e).__name__}; webhook=**")


def push_gotify(logger: Logger, server_url: str, token: str, data: dict):
    try:
        base = server_url.strip().rstrip('/')
        token = token.strip()
        if not base or not token:
            return
        parsed = urlsplit(base)
        if (
            parsed.scheme not in ('http', 'https') or not parsed.hostname
            or parsed.username is not None or '?' in base or '#' in base
        ):
            logger.error("[ Gotify ] invalid server URL")
            return

        # Never forward the application token to a redirect target.
        resp = requests.post(
            f"{base}/message",
            headers={"X-Gotify-Key": token},
            json={"title": data["title"], "message": data["desp"]},
            timeout=10,
            allow_redirects=False,
        )
        if not 200 <= resp.status_code < 300:
            logger.error(f"[ Gotify ] push HTTP error: {resp.status_code}")
            return
        try:
            result = resp.json()
        except ValueError:
            result = None
        if not isinstance(result, dict) or type(result.get("id")) is not int:
            logger.error("[ Gotify ] invalid message response")
            return
        logger.info("[ Gotify ] push success")
    except Exception as exc:
        # Response bodies and request errors can contain credentials.
        logger.error(f"[ Gotify ] push exception: {type(exc).__name__}")


def push_telegram(
    logger: Logger,
    bot_token: str,
    chat_id: str,
    data: dict,
    proxy: str = '',
    api: str = '',
    timeout: int = 30
):
    telegram_api = api.rstrip('/') if api else 'https://api.telegram.org'
    url = f'{telegram_api}/bot{bot_token}/sendMessage'

    telegram_data = {
        'chat_id': chat_id,
        'text': f"{data['title']}\n{data['desp']}"
    }

    proxies = None

    if proxy:
        proxies = {
            'http': proxy,
            'https': proxy
        }

    try:
        resp = requests.post(
            url,
            json=telegram_data,
            proxies=proxies,
            timeout=timeout
        )

        try:
            result = resp.json()
        except ValueError:
            # e.g. proxy returns an HTML error page with HTTP 200
            logger.error(
                f"[ Telegram ] push HTTP error: {resp.status_code}, "
                f"response is not JSON, check proxy or API address"
            )
            return

        if result.get('ok'):
            logger.info("[ Telegram ] push success")
        else:
            logger.error(
                f"[ Telegram ] push failed: "
                f"{result.get('description', f'HTTP {resp.status_code}')}"
            )

    except Exception as e:
        # do not log the url: it contains the bot token
        logger.error(
            f"[ Telegram ] push exception: "
            f"{type(e).__name__}"
        )
