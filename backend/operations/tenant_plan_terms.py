"""Pure commercial term validation and advisory limit indicators."""
from decimal import Decimal
import re
from .customer_credit_math import parse_money


def validate_terms(data):
    if not isinstance(data,dict):
        raise ValueError("Submit a JSON object.")
    code=data.get("plan_code")
    if not isinstance(code,str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,31}",code):
        raise ValueError("Plan code must be 2–32 lowercase letters, digits or hyphens.")
    mode=data.get("mode");interval=data.get("interval");duration=data.get("duration_days")
    amount=parse_money(data.get("amount"))
    if type(duration) is not int or not 1<=duration<=366:
        raise ValueError("Invalid term duration.")
    if amount>Decimal("99999999999.99"):
        raise ValueError("Amount outside the supported decimal range.")
    if mode=="trial":
        if interval!="none" or amount!=0 or duration>90:
            raise ValueError("Trials must be free, non-recurring and 1–90 days.")
    elif mode=="subscription":
        if interval not in ("monthly","annual") or amount<=0:
            raise ValueError("A subscription proposal needs positive terms and a billing interval.")
    else:raise ValueError("Choose trial or subscription.")
    limits={}
    for field,maximum in (("branch_limit",1000),("employee_limit",100000),("account_limit",100000)):
        value=data.get(field)
        if type(value) is not int or not 1<=value<=maximum:
            raise ValueError(field+" must be a positive integer within the supported range.")
        limits[field]=value
    return {"plan_code":code,"mode":mode,"interval":interval,"amount":amount,
        "duration_days":duration,**limits}


def limit_indicator(used,limit):
    if type(used) is not int or used<0 or type(limit) is not int or limit<=0:
        raise ValueError("Invalid usage or limit.")
    return {"used":used,"limit":limit,"remaining":max(limit-used,0),
        "state":"over_limit" if used>limit else "at_limit" if used==limit else "within_limit"}
