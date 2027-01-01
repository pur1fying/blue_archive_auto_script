from module.cafe_reward import invite_girl, to_cafe, to_no2_cafe, interaction_for_cafe_solve_method3
from module.no1_cafe_invite import (
    _implement_cafe_invite,
    judge_use_invitation_ticket,
    delay_cafe_reward_execution_time,
)


def implement(self):
    return _implement_cafe_invite(self, 2)
