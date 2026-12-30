"""配置加载（S01 接口桩）。"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """运行配置。三项均无默认值：缺失时必须报错，不得回退到超级用户或默认令牌。"""

    etl_database_url: str
    app_database_url: str
    auth_tokens_json: str


def get_settings() -> Settings:
    """读取并校验配置。"""
    raise NotImplementedError("S01 not implemented: config.get_settings")
