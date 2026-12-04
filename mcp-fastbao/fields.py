#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""快保接口字段中文化解码。

把平台内部英文 key + 数字/短码值转成保险业务人员能直接看懂的中文。
- FIELD_NAMES: 内部 key -> 中文名称
- VALUE_MAPS:  字段名 -> {原值: 中文值}
- decode_area/decode_id_address: 地区码、身份证前 6 位 -> 中国地区中文名
- decode_tree: 递归解码任意 JSON（dict/list/标量）
- humanize: decode_tree 的别名

纯标准库，零第三方依赖。所有函数都不改原始入参。
"""
import re

# ---------------------------------------------------------------------------
# 字段名 -> 中文名称
# ---------------------------------------------------------------------------
FIELD_NAMES = {
    # 客户
    "customerId": "客户ID", "customerIds": "客户ID列表", "customerName": "客户姓名",
    "customerSex": "客户性别", "customerFlag": "客户标记", "customerSource": "客户来源",
    "customerBirthdayCount": "本月生日客户数", "customerRenewalCount": "待续保客户数",
    "hostCustomerId": "户主客户ID", "mainCustomerId": "主客户ID",
    "uocCustomerId": "家庭池客户ID", "agentId": "代理人ID", "agentCode": "代理人编码",
    "agentName": "代理人姓名", "userName": "用户姓名", "userId": "用户ID",
    "tenantId": "租户ID", "unionId": "统一标识", "nickName": "昵称",
    "visitorId": "访客ID", "initial": "姓名首字母", "birthday": "出生日期",
    "age": "年龄", "selfAge": "本人年龄", "gender": "性别",
    "certificatesType": "证件类型", "certificatesNum": "证件号码",
    "certificatesNumCipher": "证件号码密文", "phoneNumber": "手机号",
    "phoneNumberCipher": "手机号密文", "idCardNo": "身份证号",
    "idCard": "身份证号", "cardNo": "证件号码",
    # 客户状态与标签
    "hostingStatus": "托管状态", "hostedCustomerCount": "已托管客户数",
    "policyNumber": "保单数", "effectivePolicyNum": "有效保单数",
    "effectivePolicyCnt": "有效保单数", "policyCount": "保单数",
    "familyPolicyCount": "家庭保单数", "claimFlag": "理赔标记",
    "isNew": "是否新客户", "criActiveLevel": "活跃等级", "criActiveStatus": "活跃状态",
    "criActiveCount": "活跃客户数", "highActiveCount": "高活跃客户数",
    "midActiveCount": "中活跃客户数", "lowActiveCount": "低活跃客户数",
    "noActivityCount": "不活跃客户数", "longTimeNoContactCount": "长期未联系客户数",
    "transactionStatus": "成交状态", "transactionCount": "成交客户数",
    "tradedCustomerCount": "已成交客户数", "notTransactionCount": "未成交客户数",
    "hostAndTradedCount": "已托管已成交", "hostAndNoTradedCount": "已托管未成交",
    "noHostAndTradedCount": "未托管已成交", "noHostAndNoTradedCount": "未托管未成交",
    "starFlag": "星级客户", "starCustomerCount": "星级客户数",
    "scoreF200": "F200评分", "score": "评分", "labelType": "标签类型",
    "labelBy": "标签来源", "isService": "是否服务客户", "isTransfer": "是否转移",
    "isMerge": "是否合并", "syncSwitch": "同步开关", "channelSource": "渠道来源",
    "createId": "创建人ID", "createTime": "创建时间", "updateTime": "更新时间",
    "zodiac": "星座", "scoreF200Count": "F200客户数",
    # 保单
    "policyNo": "保单号", "printNo": "打印号", "orderId": "订单号",
    "orderTime": "下单时间", "orderStatus": "订单状态", "orderType": "订单类型",
    "orderSource": "订单来源", "bizType": "业务类型", "policyType": "保单类型",
    "policySource": "保单来源", "policyStatus": "保单状态",
    "policyStatusPack": "保单状态(打包)", "pmStatus": "保单管理状态",
    "hostPolicyId": "托管保单ID", "inputSource": "托管来源",
    "insurer": "投保人", "insurerCardNo": "投保人证件号",
    "insurerPhone": "投保人手机号", "insured": "被保险人",
    "insuredCardNo": "被保险人证件号", "insuredName": "被保险人姓名",
    "insureName": "被保险人姓名", "insuredIdList": "被保险人ID列表",
    "insureIdList": "投保人ID列表", "insuredFamilyList": "被保家庭成员",
    "insureFamilyList": "投保家庭成员",
    "companyCode": "保险公司编码", "companyName": "保险公司",
    "productCode": "产品编码", "productName": "产品名称",
    "mainProductCode": "主险产品编码", "mainProductName": "主险产品名称",
    "guaranteePlan": "保障计划", "guaranteePlanCode": "保障计划编码",
    "underwriteDate": "承保日期", "insureStartDate": "保险起期",
    "insureEndDate": "保险止期", "recPremium": "应收保费",
    "actPremium": "实收保费", "firstPremium": "首期保费", "prem": "保费",
    "receiveFlag": "领取标记", "isUseCoupon": "是否使用优惠券",
    "outlierType": "异常类型", "agentSelfInsurance": "代理人自保",
    "agentSelfInsurancePack": "代理人自保(打包)", "isEI": "是否电子保单",
    "isEI2": "是否电子保单2", "imageState": "影像状态",
    "notCheckReason": "未检视原因", "policyCheckNum": "检视次数",
    "policyCheckStatus": "检视状态", "checkStatus": "检视状态",
    "riskGap": "保障缺口", "familyRiskReportStatus": "家庭风险报告状态",
    "pensionInsuranceReportStatus": "养老报告状态", "reportStyleCode": "报告样式编码",
    "customerPolicyRelList": "客户保单关系列表", "roleStr": "保单角色",
    "relation": "成员关系", "relationType": "成员关系类型", "relType": "关系类型",
    "memberCount": "家庭成员数", "memberList": "家庭成员列表",
    "familyInsuredList": "家庭被保险人列表", "familyMembers": "家庭成员",
    "selfCustomerName": "本人姓名", "selfAge": "本人年龄", "selfGender": "本人性别",
    "riskItems": "风险项", "riskExposure": "风险敞口",
    "existingCoverage": "已有保障", "riskGap": "保障缺口",
    # 客户画像/标签（抓包真实字段）
    "labelId": "标签ID", "labelName": "标签名称", "labelList": "标签列表",
    "customerLevel": "客户等级", "criActiveLevel": "活跃等级",
    "membershipLevel": "会员等级", "membershipActiveStatus": "会员活跃状态",
    "membershipFlag": "会员标记", "tradedIntentionLevel": "成交意向等级",
    "traded": "是否成交", "tradedNum": "成交保单数", "yearCheck": "年检标记",
    "isLongTimeNoContact": "是否长期未联系", "isStarred": "是否星级",
    "starCustomerCount": "星级客户数", "healthFlag": "健康标记",
    "healthHostFlag": "健康托管标记", "serviceFlag": "服务标记",
    "servicePlan": "服务计划", "serviceProgress": "服务进度",
    "serviceTime": "服务时间", "planTime": "计划时间",
    "lastServiceTime": "最近服务时间", "lastInsureDate": "最近投保日期",
    "lastReportTime": "最近报告时间", "lastTradedTime": "最近成交时间",
    "wechatNickName": "微信昵称", "customerPhone": "客户手机号",
    "customerPhoneCipher": "客户手机号密文", "firstPinyin": "姓名首字母",
    "pin": "首字母索引", "currentBirthday": "本月生日", "poolType": "客户池类型",
    "countInfo": "统计信息", "repurchaseCnt": "复购次数", "lackCnt": "缺口数",
    "upgradeCnt": "升级数", "recallCnt": "召回数", "toIncreaseCnt": "待增数",
    "effectivePolicyCount": "有效保单数", "extHostPolicyCount": "外部托管保单数",
    "renewalPolicyCount": "续保保单数", "viewReportCount": "报告查看数",
    "totalIncome": "总收入", "hostTime": "托管时间", "paymentDate": "缴费月份",
    "isPayment": "是否缴费", "isHostPayment": "是否托管缴费",
    "isServicePayment": "是否服务缴费", "newViewTip": "新视图提示",
    "customerMemberStr": "客户成员描述", "remark": "备注",
    # 报告/保险公司
    "reportStyle": "报告样式", "coverUrl": "封面地址", "businessType": "业务类型",
    "guaranteeType": "保障类型", "comId": "公司ID", "comName": "公司简称",
    "comFullName": "公司全称", "comLogo": "公司Logo", "hotLine": "客服热线",
    "moduleCode": "模块编码", "moduleName": "模块名称", "moduleType": "模块类型",
    "moduleGroup": "模块分组", "moduleSeq": "模块序号", "parentCode": "上级编码",
    "children": "子项", "name": "名称", "num": "数量",
    "mergeGroup": "合并分组", "mergeFlag": "合并标记", "latestFlag": "最新标记",
    "inputMode": "录入方式", "surrenderStatus": "退保状态", "isDeleted": "是否删除",
    "isSelect": "是否选中", "isEnable": "是否启用", "isShow": "是否显示",
    # 机构码（快保内部，不是国标地区码）
    "belongToAreaCenterCode": "所属区域中心编码(内部)",
    "belongToLegalCode": "所属法人编码(内部)",
    "belongToCompanyCode": "所属公司编码(内部)",
    "belongToTradingCenterCode": "所属交易中心编码(内部)",
    "belongToSalesCenterCode": "所属销售中心编码(内部)",
    "areaType": "区域类型", "agentRank": "代理人等级",
    "saleUserId": "销售用户ID", "pId": "保单主键", "partitionId": "分区ID",
    # 通用结构字段
    "datas": "数据", "data": "数据", "total": "总数", "count": "数量",
    "allCount": "全部数量", "allHostCount": "全部托管数",
    "list": "列表", "pageNum": "页码", "pageSize": "每页条数",
    "pages": "总页数", "size": "当前页条数", "startRow": "起始行",
    "endRow": "结束行", "current": "当前页", "hasPreviousPage": "是否有上一页",
    "hasNextPage": "是否有下一页", "isFirstPage": "是否首页",
    "isLastPage": "是否末页", "prePage": "上一页", "nextPage": "下一页",
    "navigatePages": "导航页数", "navigatepageNums": "导航页码",
    "navigateFirstPage": "导航首页", "navigateLastPage": "导航末页",
    "resp_code": "业务状态码", "resp_msg": "业务消息", "key": "密钥",
    "timestamp": "时间戳", "encrypted": "是否加密", "payload": "加密载荷",
    "seq": "序号", "sequence": "顺序", "labelBy": "标签来源",
    "oneYearCountType": "一年期类型", "needRenewNum": "待续保数",
    "noYearCheckCount": "未年检数", "noCheckPolicyCount": "未检视保单数",
    "waitPayCount": "待支付数", "waitReceiptCount": "待回执数",
    "waitVisitCount": "待拜访数", "pendingFollowUpPolicyCount": "待跟进保单数",
    "followUpPolicyCount": "跟进保单数", "newHostPolicyCount": "新增托管保单数",
    "monthNewCustomerCount": "本月新增客户数", "yearNewCustomerCount": "本年新增客户数",
    "todayNewCount": "今日新增数", "rewardType": "奖励类型",
    "limitType": "限制类型", "limitScope": "限制范围",
    "limitCount": "限制数量", "limitTotalCount": "限制总数",
    "limitService": "限制服务", "dataType": "数据类型",
    "isBind": "是否绑定", "isCashier": "是否收银", "isChannel": "是否渠道",
    "isKbc": "是否快保客户", "isLimited": "是否受限", "isPaidHost": "是否已付费托管",
    "isSelected": "是否选中", "isUseCoupon": "是否使用优惠券",
    "hasProtectionFlag": "是否有保障", "showAssistantFlag": "显示助手标记",
    "showChartFlag": "显示图表标记", "noReclose": "未重保数",
    "healthHostFlag": "健康托管标记", "bindCustomerCount": "绑定客户数",
    "totalVisitorCount": "访客总数", "f200Count": "F200客户数",
    "f200FamilyCount": "F200家庭数", "oneYearCountType": "一年期类型",
    # 在售产品库（kbc-mpls）
    "productId": "产品ID", "productCode": "产品编码", "productName": "产品名称",
    "shortProductName": "产品简称", "companyId": "保险公司ID", "companyName": "保险公司",
    "productType": "产品类型代码", "productChannel": "销售渠道", "saleLabels": "可售标签",
    "unSaleLabels": "停售标签", "marketLabels": "市场标签", "conditionLabels": "投保条件",
    "isLongAndOnline": "是否长期线上产品", "homeHeaderImgPath": "产品头图地址",
    "productDetailLink": "产品详情链接", "productPCDetailLink": "电脑端产品详情链接",
    "productDataLink": "产品资料链接", "menuId": "栏目ID", "menuType": "栏目类型",
    "menuName": "栏目名称", "wechatAuth": "微信认证标记",
    "payPeriodLabel": "缴费方式", "minPrem": "最低保费", "minAmount": "最低保额",
    "commissionShowType": "佣金展示方式", "maxCommissionRate": "最高佣金率",
    "shareType": "分享渠道", "redirectType": "跳转类型", "redirectUrl": "跳转链接",
    "wechatAuthDTO": "微信认证信息", "onlineWhiteList": "线上白名单",
    "productStatus": "产品状态", "insureCode": "投保编码", "signing": "签约标记",
    "saleChannel": "销售渠道明细", "sale": "销售标记", "productRiskLevel": "产品风险等级",
    "minAge": "最低投保年龄", "minAgeUnit": "年龄单位", "maxAge": "最高投保年龄",
    "makePlanUrl": "计划书链接", "productPageUrl": "产品页链接",
    "planProductId": "计划书产品ID", "online": "是否上线", "cpsUrl": "CPS链接",
    "primaryInsuranceCode": "主险编码", "primaryInsuranceName": "主险名称",
    "secondaryInsuranceCode": "附加险编码", "secondaryInsuranceName": "附加险名称",
    "forSale": "是否可售", "accountType": "账户类型",
    # 产品详情 / 产品资料（noauth/product/detail、product/data）
    "isTemporarily": "是否停售", "salesType": "销售类型", "customParam": "自定义参数",
    "planLiabs": "计划责任", "rideliabs": "附加险责任", "liabExtra": "责任扩展",
    "payType": "缴费方式", "plans": "保障计划", "infos": "资料分组",
    "customInfos": "自定义资料", "infoSort": "资料排序", "dataType": "资料类型",
    "productFullName": "产品全称", "comId": "保险公司ID", "comName": "保险公司",
    "hotLine": "客服电话", "mergeGroup": "所属集团", "mergeCompanyCode": "集团编码",
    "mergeFlag": "合并标记", "firstPinyin": "首字母拼音", "comLogo": "公司Logo",
    "label": "标签名称", "value": "标签值", "name": "名称",
    # 产品责任/资料审计补充（全工具实调 97 个未登记键）
    "child": "下级地区", "product": "产品资料", "fileType": "资料类型",
    "fileFormatType": "文件格式", "fileName": "文件名", "downloadFilePath": "下载地址",
    "nameCn": "中文名称", "nameEn": "英文名称", "showCn": "显示名称",
    "recordTime": "记录时间", "recordType": "记录类型", "browseTime": "浏览时间",
    "typeName": "类型名称", "shareAllCount": "分享总数", "supportName": "支持名称",
    "specialDesc": "特别说明", "supportDesc": "支持说明", "isShareShow": "是否展示分享",
    "link": "链接", "coveragePeriod": "保障期间", "recordMap": "记录映射",
    "condition": "条件", "ageLabel": "年龄标签", "ageInsured": "投保年龄",
    "agePet": "宠物年龄", "genderLabel": "性别标签", "permLabel": "权限标签",
    "jobRangeType": "职业类别", "waitPeriod": "等待期", "hesitateConfig": "犹豫期配置",
    "planCondition": "计划条件", "clacType": "计算类型", "insureTypeOne": "投保类型一",
    "insureTypeTwoName": "投保类型二", "isShowCustomer": "是否对客户展示",
    "isShowShareCustomer": "是否对分享客户展示", "marketAttributes": "市场属性",
    "suggestMessage": "建议文案", "keyWords": "关键词", "theme": "主题",
    "agentVideoImgPath": "代理人视频封面", "agentVideoUrl": "代理人视频地址",
    "nonAgentVideoImgPath": "非代理人视频封面", "nonAgentVideoUrl": "非代理人视频地址",
    "activityBarImgPath": "活动栏图片", "activityBarPath": "活动栏路径",
    "isCountdownType": "是否倒计时", "featureImgPaths": "特色图片列表",
    "showCompanyLogo": "是否显示公司Logo", "audioName": "音频名称", "audioUrl": "音频地址",
    "recordNO": "记录编号", "labelIds": "标签ID列表", "labels": "标签列表",
    "labelPaths": "标签路径列表", "labelFlags": "标签标记", "discountTips": "优惠提示",
    "supportLabels": "支持标签", "companyLogo": "公司Logo", "comType": "公司类型",
    "fullComName": "公司全称", "preSale": "售前", "userGroupId": "用户组ID",
    "maxInternalTotal": "内部上限", "maxExternalTotal": "外部上限",
    "agencyCompany": "代理机构", "onlyShow": "仅展示", "tips": "提示",
    "isMaintain": "是否维护中", "businessChannel": "业务渠道",
    "insuranceCategoryCode": "险种分类编码", "startTime": "开始时间", "endTime": "结束时间",
    "qualification": "资格", "identityType": "身份类型", "testAuth": "测试权限",
    "totalCount": "总数", "unTradedCustomerCount": "未成交客户数",
    "f200Url": "F200链接", "hostAndTradedUrl": "已托管已成交链接",
    "hostAndNoTradedUrl": "已托管未成交链接", "noHostAndTradedUrl": "未托管已成交链接",
    "noHostAndNoTradedUrl": "未托管未成交链接", "noActivityUrl": "不活跃客户链接",
    "productLiabId": "责任ID", "productLiabCode": "责任编码", "liabGroupId": "责任组ID",
    "productLiabName": "责任名称", "productLiabDesc": "责任描述",
    "productLiabFormula": "责任公式", "amountFormulaExpression": "保额公式表达式",
    "productLiabSort": "责任排序", "amountFormula": "保额公式",
    "creator": "创建人", "liabId": "责任ID", "optionalLiab": "可选责任",
    "shareSubHeading": "分享副标题", "recommendProductType": "推荐产品类型",
    "recommendProductName": "推荐产品名称", "recommendProductDetailLink": "推荐产品详情链接",
    "recommendProductDataLink": "推荐产品资料链接", "recommendProductCode": "推荐产品编码",
    "recommendMarketLabel": "推荐产品市场标签", "recommendConditionLabels": "推荐产品投保条件",
    # 实调补充：客户总览/画像/服务记录/托管保单/产品库
    "activeDistribution": "活跃分布", "criCount": "CRI客户数",
    "highActiveRatio": "高活跃占比", "midActiveRatio": "中活跃占比",
    "lowActiveRatio": "低活跃占比", "monthEndCustomerCountList": "月末客户数列表",
    "coreLabels": "核心标签", "riskLabels": "风险标签", "businessLabels": "业务标签",
    "familyLabels": "家庭标签", "financeLabels": "财务标签",
    "longTermInterestLabels": "长期利益标签", "suggestion": "建议",
    "searchCount": "是否统计总数", "hostCreatTime": "托管创建时间",
    "createHostTime": "创建托管时间", "lastViewTime": "最近查看时间",
    "yearPayPremium": "年缴保费", "educationLevel": "学历",
    "maritalStatus": "婚姻状况", "introCustomerId": "介绍人客户ID",
    "introCustomerName": "介绍人姓名", "labelListStr": "标签列表文本",
    "company": "公司", "position": "职位",
    "allowShare": "是否允许分享", "businessTypeDes": "业务类型描述",
    "buttonName": "按钮名称", "connectDuration": "连接时长",
    "defineType": "定义类型", "id": "记录ID", "itemName": "项目名称",
    "lastTime": "最近时间", "progressDes": "进度描述",
    "progressType": "进度类型", "projectType": "项目类型",
    "sid": "服务记录ID", "stId": "服务模板ID", "sort": "排序",
    "svEndTime": "服务结束时间", "svStartTime": "服务开始时间",
    "svProjectName": "服务项目名", "svTagList": "服务标签列表",
    "title": "标题", "type": "类型", "updateType": "更新类型",
    "content": "内容", "contents": "内容列表",
    "aplsProductCode": "APLS产品编码", "claimAllowanceTag": "理赔津贴标记",
    "containLegalBeneficiary": "是否含法定受益人", "convertTag": "转换标记",
    "coverYearsFlag": "保障年期标记", "currency": "币种",
    "effectiveDate": "生效日期", "estimatedPremium": "预估保费",
    "exemptionFlag": "豁免标记", "extendsOrRecursionFlag": "延展或递归标记",
    "guaranteePeriodType": "保障期间类型", "hostPolicyIds": "托管保单ID列表",
    "hostingDate": "托管日期", "insuranceNumber": "被保人数",
    "insureId": "投保人ID", "insuredPhone": "被保人手机号",
    "is1np": "是否1NP保单", "tchLevel": "等级", "tchActiveStatus": "活跃状态",
    "lapDate": "下次缴费日期", "liabs": "保障责任", "liabsType": "责任类型",
    "notStandardFlag": "非标体标记", "operateRiskName2": "险种分类名称2",
    "payEndStatus": "缴费期满状态", "payYears": "缴费年限",
    "pid": "产品主键", "preferentialClaim": "优选理赔标记",
    "riskCode": "风险代码", "riskName": "风险名称", "riskType": "风险类型",
    "staPremium": "标准保费", "v1Value": "扩展数值1", "v2Value": "扩展数值2",
    "v3Value": "扩展数值3", "beneficiaryList": "受益人列表",
    "companyCodes": "保险公司编码列表", "allowPreservation": "是否允许保全",
    "activityLabelPath": "活动标签图片地址", "beforeStatusText": "变更前状态描述",
    "presaleMsg": "售前提示", "productImgPaths": "产品图片地址列表",
    "productMinImgPath": "产品缩略图地址", "sourceId": "来源产品ID",
    "sourceName": "来源产品名称", "suggest": "建议", "wechatAuthUrl": "微信授权链接",
}

# ---------------------------------------------------------------------------
# 枚举值 -> 中文
# ---------------------------------------------------------------------------
BOOL_CN = {"Y": "是", "N": "否", "1": "是", "0": "否", "true": "是", "false": "否",
           True: "是", False: "否"}

# 平台字典 pm.familyRelation（抓包实测）：1本人 2妻子 3丈夫 4儿子 5女儿
# 6父亲 7母亲 8孙子 9孙女 10外孙 11外孙女 12姐姐 13妹妹 14哥哥 15弟弟
# 16爷爷 17奶奶 18外公 19外婆 20儿媳 21公公 22女婿 23岳父 24其他家庭成员
RELATION_CN = {"1": "本人", "2": "妻子", "3": "丈夫", "4": "儿子", "5": "女儿",
               "6": "父亲", "7": "母亲", "8": "孙子", "9": "孙女",
               "10": "外孙", "11": "外孙女", "12": "姐姐", "13": "妹妹",
               "14": "哥哥", "15": "弟弟", "16": "爷爷", "17": "奶奶",
               "18": "外公", "19": "外婆", "20": "儿媳", "21": "公公",
               "22": "女婿", "23": "岳父", "24": "其他家庭成员"}
_RELATION_BOTH = dict(RELATION_CN)
_RELATION_BOTH.update({int(k): v for k, v in RELATION_CN.items()})

# 原则：只写有明文证据的映射。码表来自 pm(74)/uoc(82)/mpls(16) 的 dics + dicItems；
# 查不到字典的码值不猜中文，输出时带「字段名码」标记供人工核对。
VALUE_MAPS = {
    # 布尔/标记类：Y/N 与 0/1 在真实响应里语义明确
    "starFlag": BOOL_CN, "isStarred": BOOL_CN,
    "agentSelfInsurance": BOOL_CN, "agentSelfInsurancePack": BOOL_CN,
    "hasProtectionFlag": BOOL_CN, "showChartFlag": BOOL_CN, "showAssistantFlag": BOOL_CN,
    "isEI": BOOL_CN, "isEI2": BOOL_CN, "isMerge": BOOL_CN, "isTransfer": BOOL_CN,
    "isService": BOOL_CN, "isBind": BOOL_CN, "isCashier": BOOL_CN,
    "isChannel": BOOL_CN, "isKbc": BOOL_CN, "isLimited": BOOL_CN,
    "isPaidHost": BOOL_CN, "isSelected": BOOL_CN, "isUseCoupon": BOOL_CN,
    "syncSwitch": BOOL_CN, "isNew": BOOL_CN, "claimFlag": BOOL_CN,
    "isDeleted": BOOL_CN, "isEnable": BOOL_CN, "isShow": BOOL_CN,
    "isPayment": BOOL_CN, "isLongTimeNoContact": BOOL_CN, "latestFlag": BOOL_CN,
    "mergeFlag": BOOL_CN, "healthFlag": BOOL_CN, "healthHostFlag": BOOL_CN,
    "forSale": BOOL_CN, "online": BOOL_CN, "isLongAndOnline": BOOL_CN,
    "allowPreservation": BOOL_CN, "allowShare": BOOL_CN,
    "containLegalBeneficiary": BOOL_CN, "exemptionFlag": BOOL_CN,
    "notStandardFlag": BOOL_CN, "preferentialClaim": BOOL_CN,
    "convertTag": BOOL_CN, "claimAllowanceTag": BOOL_CN,
    # 有 hostTime 对照：1=已托管，0=未托管；交易状态有 traded 字段对照
    "hostingStatus": {"0": "未托管", "1": "已托管", 0: "未托管", 1: "已托管"},
    "transactionStatus": {"0": "未成交", "1": "已成交", 0: "未成交", 1: "已成交"},
    # 业务码 0=成功；401/402 由前端拦截器行为证实（resp_code 402 对应未传 token）
    "resp_code": {"0": "成功", "200": "成功", "400": "参数错误",
                  "401": "登录失效", "402": "未传入token"},
}

# 平台租户字典：从 dics + dicItems 实拉，逐项照抄，不猜码值。
try:
    from dict_maps import (VALUE_MAPS as _PLATFORM_DICT_MAPS,
                           UOC_VALUE_MAPS as _UOC_DICT_MAPS,
                           PRODUCT_VALUE_MAPS as _PRODUCT_DICT_MAPS)
    VALUE_MAPS.update(_PLATFORM_DICT_MAPS)
    UOC_VALUE_MAPS = {k: dict(v) for k, v in _UOC_DICT_MAPS.items()}
    PRODUCT_VALUE_MAPS = {k: dict(v) for k, v in _PRODUCT_DICT_MAPS.items()}
except Exception:
    UOC_VALUE_MAPS = {}
    PRODUCT_VALUE_MAPS = {"gender": {"F": "女性专属", "M": "男性专属", "FM": "男女均可"}}

# getFamilySecurity 的真实响应用 F/M 表示性别，字典只有 1/2，按实测补上。
for _k in ("gender", "customerSex", "selfGender"):
    VALUE_MAPS.setdefault(_k, {}).update({"M": "男", "F": "女"})

# uoc.dic.relation.detail 比 pm.familyRelation 多 27=同车主。
VALUE_MAPS.setdefault("relation", {}).update({"27": "同车主", 27: "同车主"})

# uoc.dic.self.insurance 比通用布尔多 M/R/E；不能改 BOOL_CN 本体，按字段复制。
for _k in ("agentSelfInsurance", "agentSelfInsurancePack"):
    VALUE_MAPS[_k] = dict(VALUE_MAPS.get(_k) or BOOL_CN)
    VALUE_MAPS[_k].update({"M": "互保件", "R": "亲属自保件", "E": "亲属互保件"})

# 同名字段跨接口口径不同：托管来源实测 10=平台自动、6=手动导入、5=手动录入，
# pageForView 另见 8/0，9 暂无明文码表，按「未确认」中文输出，不裸码。
HOST_INPUT_SOURCE = {"10": "平台自动托管", "6": "手动导入", "5": "手动录入",
                     "8": "手动导入托管", "0": "手动录入托管", "9": "未确认托管来源（9）",
                     10: "平台自动托管", 6: "手动导入", 5: "手动录入",
                     8: "手动导入托管", 0: "手动录入托管", 9: "未确认托管来源（9）"}
HISTORY_INPUT_SOURCE = {"10": "平台自动托管", "6": "手动导入", "5": "手动录入",
                        10: "平台自动托管", 6: "手动导入", 5: "手动录入"}
# 默认兜底：两个接口出现过的码值都认识，避免任何工具漏出裸码。
VALUE_MAPS["inputSource"] = dict(HOST_INPUT_SOURCE)

# uoc.guarantee.period 明文只有 02/03/04；实调另见 0/1，无字典，按未确认中文输出。
VALUE_MAPS.setdefault("guaranteePeriodType", {}).update({
    "0": "未确认保障期间类型（0）", "1": "未确认保障期间类型（1）",
    0: "未确认保障期间类型（0）", 1: "未确认保障期间类型（1）",
})

# 客户侧 channelSource 会返回 "0"，uoc 字典只有 1-11，按未确认中文输出。
VALUE_MAPS.setdefault("channelSource", {}).update({"0": "未确认渠道来源（0）", 0: "未确认渠道来源（0）"})

# 风险等级无明文租户字典；BASE/HIGH/MIDDLE 按英文原义译中文，不冒充平台字典。
VALUE_MAPS.setdefault("riskType", {}).update({
    "BASE": "基础风险", "MIDDLE": "中等风险", "HIGH": "高风险",
    "0": "未确认风险类型（0）", 0: "未确认风险类型（0）",
})

# 别名字段沿用同一码表，避免 educationLevel 等漏码。
VALUE_MAPS.setdefault("educationLevel", VALUE_MAPS.get("education", {}))

# server.py 按工具传入的覆盖表：统一订单口径 / 产品库口径。
UOC_OVERRIDES = dict(UOC_VALUE_MAPS)
UOC_OVERRIDES["guaranteePeriodType"] = dict(VALUE_MAPS["guaranteePeriodType"])
UOC_OVERRIDES["channelSource"] = dict(VALUE_MAPS["channelSource"])
UOC_OVERRIDES["riskType"] = dict(VALUE_MAPS["riskType"])
PRODUCT_OVERRIDES = dict(PRODUCT_VALUE_MAPS)

# 已识别为枚举/内部码、但没有明文码表的字段。这些字段的值保持原样输出，
# 不猜测中文含义；在此登记便于调用方知道它们是码而不是自由文本。
UNVERIFIED_CODE_FIELDS = {
    "labelType", "labelBy", "poolType", "customerLevel", "criActiveLevel",
    "membershipLevel", "membershipActiveStatus", "tradedIntentionLevel",
    "bizType", "businessType", "guaranteeType", "pmStatus",
    "outlierType", "receiveFlag", "customerSource",
    "moduleType", "moduleGroup", "servicePlan", "serviceProgress",
    "surrenderStatus", "criActiveStatus",
}

# 纯内部控制字段，对用户无业务含义，输出时直接丢弃，
# 避免 dataType=2 这类无字典可依的裸码出现在结果里。
DROP_FIELDS = {"dataType"}

# ---------------------------------------------------------------------------
# 行政区划码（GB/T 2260）——省级全表 + 常见地市级
# 6 位码：前 2 位省、中 2 位市、后 2 位县/区
# ---------------------------------------------------------------------------
PROVINCES = {
    "11": "北京市", "12": "天津市", "13": "河北省", "14": "山西省",
    "15": "内蒙古自治区", "21": "辽宁省", "22": "吉林省", "23": "黑龙江省",
    "31": "上海市", "32": "江苏省", "33": "浙江省", "34": "安徽省",
    "35": "福建省", "36": "江西省", "37": "山东省", "41": "河南省",
    "42": "湖北省", "43": "湖南省", "44": "广东省", "45": "广西壮族自治区",
    "46": "海南省", "50": "重庆市", "51": "四川省", "52": "贵州省",
    "53": "云南省", "54": "西藏自治区", "61": "陕西省", "62": "甘肃省",
    "63": "青海省", "64": "宁夏回族自治区", "65": "新疆维吾尔自治区",
    "71": "台湾省", "81": "香港特别行政区", "82": "澳门特别行政区",
}

# 地市级码（前 4 位）——覆盖主要城市；未收录的退回到省级 + 原码
CITIES = {
    "1101": "北京市", "1201": "天津市", "1301": "石家庄市", "1302": "唐山市",
    "1304": "邯郸市", "1306": "保定市", "1307": "张家口市", "1308": "承德市",
    "1309": "沧州市", "1310": "廊坊市", "1311": "衡水市",
    "1401": "太原市", "1402": "大同市", "1403": "阳泉市", "1404": "长治市",
    "1405": "晋城市", "1406": "朔州市", "1407": "晋中市", "1408": "运城市",
    "1409": "忻州市", "1410": "临汾市", "1411": "吕梁市",
    "1501": "呼和浩特市", "1502": "包头市", "1503": "乌海市", "1504": "赤峰市",
    "1506": "鄂尔多斯市", "1508": "呼伦贝尔市",
    "2101": "沈阳市", "2102": "大连市", "2103": "鞍山市", "2104": "抚顺市",
    "2106": "本溪市", "2107": "丹东市", "2108": "锦州市", "2110": "辽阳市",
    "2112": "朝阳市", "2113": "盘锦市", "2114": "葫芦岛市",
    "2201": "长春市", "2202": "吉林市", "2203": "四平市", "2204": "辽源市",
    "2205": "通化市", "2206": "白山市", "2207": "松原市", "2208": "白城市",
    "2301": "哈尔滨市", "2302": "齐齐哈尔市", "2303": "鸡西市", "2304": "鹤岗市",
    "2305": "双鸭山市", "2306": "大庆市", "2307": "伊春市", "2308": "佳木斯市",
    "2309": "七台河市", "2310": "牡丹江市", "2311": "黑河市", "2312": "绥化市",
    "3101": "上海市", "3201": "南京市", "3202": "无锡市", "3203": "徐州市",
    "3204": "常州市", "3205": "苏州市", "3206": "南通市", "3207": "连云港市",
    "3208": "淮安市", "3209": "盐城市", "3210": "扬州市", "3211": "镇江市",
    "3212": "泰州市", "3213": "宿迁市",
    "3301": "杭州市", "3302": "宁波市", "3303": "温州市", "3304": "嘉兴市",
    "3305": "湖州市", "3306": "绍兴市", "3307": "金华市", "3308": "衢州市",
    "3309": "舟山市", "3310": "台州市", "3311": "丽水市",
    "3401": "合肥市", "3402": "芜湖市", "3403": "蚌埠市", "3404": "淮南市",
    "3405": "马鞍山市", "3406": "淮北市", "3407": "铜陵市", "3408": "安庆市",
    "3410": "黄山市", "3411": "滁州市", "3412": "阜阳市", "3413": "宿州市",
    "3415": "六安市", "3416": "亳州市", "3417": "池州市", "3418": "宣城市",
    "3501": "福州市", "3502": "厦门市", "3503": "莆田市", "3504": "三明市",
    "3505": "泉州市", "3506": "漳州市", "3507": "南平市", "3508": "龙岩市",
    "3509": "宁德市",
    "3601": "南昌市", "3602": "景德镇市", "3603": "萍乡市", "3604": "九江市",
    "3605": "新余市", "3606": "鹰潭市", "3607": "赣州市", "3608": "吉安市",
    "3609": "宜春市", "3610": "抚州市", "3611": "上饶市",
    "3701": "济南市", "3702": "青岛市", "3703": "淄博市", "3704": "枣庄市",
    "3705": "东营市", "3706": "烟台市", "3707": "潍坊市", "3708": "济宁市",
    "3709": "泰安市", "3710": "威海市", "3711": "日照市", "3713": "临沂市",
    "3714": "德州市", "3715": "聊城市", "3716": "滨州市", "3717": "菏泽市",
    "4101": "郑州市", "4102": "开封市", "4103": "洛阳市", "4104": "平顶山市",
    "4105": "安阳市", "4106": "鹤壁市", "4107": "新乡市", "4108": "焦作市",
    "4109": "濮阳市", "4110": "许昌市", "4111": "漯河市", "4112": "三门峡市",
    "4113": "南阳市", "4114": "商丘市", "4115": "信阳市", "4116": "周口市",
    "4117": "驻马店市", "4190": "济源市",
    "4201": "武汉市", "4202": "黄石市", "4203": "十堰市", "4205": "宜昌市",
    "4206": "襄阳市", "4207": "鄂州市", "4208": "荆门市", "4209": "孝感市",
    "4210": "荆州市", "4211": "黄冈市", "4212": "咸宁市", "4213": "随州市",
    "4228": "恩施土家族苗族自治州",
    "4301": "长沙市", "4302": "株洲市", "4303": "湘潭市", "4304": "衡阳市",
    "4305": "邵阳市", "4306": "岳阳市", "4307": "常德市", "4308": "张家界市",
    "4309": "益阳市", "4310": "郴州市", "4311": "永州市", "4312": "怀化市",
    "4313": "娄底市", "4331": "湘西土家族苗族自治州",
    "4401": "广州市", "4402": "韶关市", "4403": "深圳市", "4404": "珠海市",
    "4405": "汕头市", "4406": "佛山市", "4407": "江门市", "4408": "湛江市",
    "4409": "茂名市", "4412": "肇庆市", "4413": "惠州市", "4414": "梅州市",
    "4415": "汕尾市", "4416": "河源市", "4417": "阳江市", "4418": "清远市",
    "4419": "东莞市", "4420": "中山市", "4421": "江门市", "4451": "潮州市",
    "4452": "揭阳市", "4453": "云浮市",
    "4501": "南宁市", "4502": "柳州市", "4503": "桂林市", "4504": "梧州市",
    "4505": "北海市", "4506": "防城港市", "4507": "钦州市", "4508": "贵港市",
    "4509": "玉林市", "4510": "百色市", "4511": "贺州市", "4512": "河池市",
    "4513": "来宾市", "4514": "崇左市",
    "4601": "海口市", "4602": "三亚市", "4603": "三沙市", "4604": "儋州市",
    "5001": "重庆市", "5101": "成都市", "5103": "自贡市", "5104": "攀枝花市",
    "5105": "泸州市", "5106": "德阳市", "5107": "绵阳市", "5108": "广元市",
    "5109": "遂宁市", "5110": "内江市", "5111": "乐山市", "5113": "南充市",
    "5114": "眉山市", "5115": "宜宾市", "5116": "广安市", "5117": "达州市",
    "5118": "雅安市", "5119": "巴中市", "5120": "资阳市",
    "5201": "贵阳市", "5202": "六盘水市", "5203": "遵义市", "5204": "安顺市",
    "5205": "毕节市", "5206": "铜仁市", "5223": "黔西南布依族苗族自治州",
    "5226": "黔东南苗族侗族自治州", "5227": "黔南布依族苗族自治州",
    "5301": "昆明市", "5303": "曲靖市", "5304": "玉溪市", "5305": "保山市",
    "5306": "昭通市", "5307": "丽江市", "5308": "普洱市", "5309": "临沧市",
    "5323": "楚雄彝族自治州", "5325": "红河哈尼族彝族自治州",
    "5326": "文山壮族苗族自治州", "5328": "西双版纳傣族自治州",
    "5329": "大理白族自治州", "5331": "德宏傣族景颇族自治州",
    "5401": "拉萨市", "5402": "日喀则市", "5403": "昌都市", "5404": "林芝市",
    "5405": "山南市", "5406": "那曲市",
    "6101": "西安市", "6102": "铜川市", "6103": "宝鸡市", "6104": "咸阳市",
    "6105": "渭南市", "6106": "延安市", "6107": "汉中市", "6108": "榆林市",
    "6109": "安康市", "6110": "商洛市",
    "6201": "兰州市", "6202": "嘉峪关市", "6203": "金昌市", "6204": "白银市",
    "6205": "天水市", "6206": "武威市", "6207": "张掖市", "6208": "平凉市",
    "6209": "酒泉市", "6210": "庆阳市", "6211": "定西市", "6212": "陇南市",
    "6229": "临夏回族自治州", "6230": "甘南藏族自治州",
    "6301": "西宁市", "6302": "海东市", "6322": "海北藏族自治州",
    "6323": "黄南藏族自治州", "6325": "海南藏族自治州",
    "6326": "果洛藏族自治州", "6327": "玉树藏族自治州",
    "6328": "海西蒙古族藏族自治州",
    "6401": "银川市", "6402": "石嘴山市", "6403": "吴忠市", "6404": "固原市",
    "6405": "中卫市",
    "6501": "乌鲁木齐市", "6502": "克拉玛依市", "6504": "吐鲁番市",
    "6505": "哈密市", "6523": "昌吉回族自治州", "6527": "博尔塔拉蒙古自治州",
    "6528": "巴音郭楞蒙古自治州", "6529": "阿克苏地区",
    "6530": "克孜勒苏柯尔克孜自治州", "6531": "喀什地区", "6532": "和田地区",
    "6540": "伊犁哈萨克自治州", "6542": "塔城地区", "6543": "阿勒泰地区",
}

# 常见区县码（身份证前 6 位高频值）
COUNTIES = {
    "110101": "东城区", "110102": "西城区", "110105": "朝阳区",
    "110106": "丰台区", "110108": "海淀区", "110111": "房山区",
    "110112": "通州区", "110114": "昌平区",
    "310101": "黄浦区", "310104": "徐汇区", "310105": "长宁区",
    "310106": "静安区", "310107": "普陀区", "310110": "杨浦区",
    "310112": "闵行区", "310113": "宝山区", "310115": "浦东新区",
    "440301": "福田区", "440303": "罗湖区", "440304": "南山区",
    "440305": "宝安区", "440306": "龙岗区", "440307": "龙华区",
    "440106": "天河区", "440103": "荔湾区", "440104": "越秀区",
    "440111": "白云区", "440113": "番禺区",
    "510104": "锦江区", "510105": "青羊区", "510106": "金牛区",
    "510107": "武侯区", "510108": "成华区",
    "610102": "新城区", "610103": "碑林区", "610104": "莲湖区",
    "610111": "灞桥区", "610112": "未央区", "610113": "雁塔区",
    "610114": "阎良区", "610115": "临潼区", "610116": "长安区",
    "420102": "江岸区", "420103": "江汉区", "420104": "硚口区",
    "420105": "汉阳区", "420106": "武昌区", "420111": "洪山区",
    "330102": "上城区", "330103": "下城区", "330104": "江干区",
    "330105": "拱墅区", "330106": "西湖区", "330108": "滨江区",
    "320102": "玄武区", "320104": "秦淮区", "320105": "建邺区",
    "320106": "鼓楼区", "320113": "栖霞区",
    "370102": "历下区", "370103": "市中区", "370105": "天桥区",
    "370112": "历城区",
    "130102": "长安区", "130104": "桥西区", "130105": "新华区",
    "140105": "小店区", "140106": "迎泽区", "140107": "杏花岭区",
    "230102": "道里区", "230103": "南岗区", "230106": "香坊区",
    "350102": "鼓楼区", "350103": "台江区", "350104": "仓山区",
    "360102": "东湖区", "360103": "西湖区", "360104": "青云谱区",
    "410102": "中原区", "410103": "二七区", "410105": "金水区",
    "430102": "芙蓉区", "430103": "天心区", "430104": "岳麓区",
    "430105": "开福区", "430111": "雨花区",
    "450102": "兴宁区", "450103": "青秀区", "450105": "江南区",
    "530102": "五华区", "530103": "盘龙区", "530112": "西山区",
    "620102": "城关区", "620103": "七里河区",
    "640104": "兴庆区", "640105": "西夏区", "640106": "金凤区",
}


def decode_area(code):
    """地区码 -> 中国地区中文名。

    - 6 位国标行政区划码（身份证前 6 位）-> "省/市/区县"。
    - 4 位码 -> "省/市"。
    - 快保内部机构码（10 位，如 1451000000）-> 明确标注为内部编码，不冒充国标地区。
    - 无法识别 -> 返回原值。
    """
    s = str(code or "").strip()
    if not s:
        return ""
    if s.isdigit() and len(s) >= 8:
        return "%s（内部机构编码）" % s
    if not s.isdigit() or len(s) not in (4, 6):
        return s
    prov = PROVINCES.get(s[:2])
    if not prov:
        return s
    if len(s) == 4:
        city = CITIES.get(s)
        return "%s/%s" % (prov, city) if city else "%s/%s" % (prov, s)
    county = COUNTIES.get(s)
    if county:
        city = CITIES.get(s[:4], "")
        return "/".join(x for x in (prov, city, county) if x)
    city = CITIES.get(s[:4])
    if city:
        return "%s/%s/%s" % (prov, city, s[4:])
    return "%s/%s" % (prov, s)


def decode_id_address(card_no):
    """从 18 位身份证号提取前 6 位地区码并解析成中文地区名。"""
    s = str(card_no or "").strip()
    if len(s) != 18 or not s[:6].isdigit():
        return ""
    return decode_area(s[:6])


def decode_value(field, value, overrides=None):
    """按字段名解码单个值；overrides 用于接口间码值不同的字段。"""
    if value is None:
        return ""
    mp = (overrides or {}).get(field) or VALUE_MAPS.get(field)
    if mp:
        if value in mp:
            return mp[value]
        key = str(value)
        if key in mp:
            return mp[key]
        # 未知枚举值：保留原值并标注，便于人工核对
        return "%s（%s码）" % (value, field)
    return value


_YM_RE = re.compile(r"^(20\d{2})(0[1-9]|1[0-2])$")

def dynamic_field_name(key):
    """客户总览里的 202607 这类月份键 -> 2026年7月客户数。"""
    m = _YM_RE.match(str(key))
    return "%s年%d月客户数" % (m.group(1), int(m.group(2))) if m else None

CARD_FIELDS = {"insurerCardNo", "insuredCardNo", "certificatesNum", "idCardNo", "idCard", "cardNo"}
AREA_FIELDS = {"belongToAreaCenterCode", "belongToLegalCode", "belongToCompanyCode",
               "belongToTradingCenterCode", "belongToSalesCenterCode"}


def decode_record(record, deep=True, overrides=None):
    """递归解码 dict：key 换中文名，value 换中文值，证件号附加地区解析。"""
    if not isinstance(record, dict):
        return record
    out = {}
    for key, value in record.items():
        # 密文字段（如 certificatesNumCipher / phoneNumberCipher）对业务无意义，
        # 且一旦前端密钥泄露等同明文，统一在输出层剔除。
        if key in DROP_FIELDS or str(key).lower().endswith("cipher"):
            continue
        name = dynamic_field_name(key) or FIELD_NAMES.get(key, key)
        if deep and isinstance(value, dict):
            decoded = decode_record(value, True, overrides)
        elif deep and isinstance(value, list):
            decoded = [decode_record(x, True, overrides) if isinstance(x, dict)
                       else (decode_tree(x, overrides) if isinstance(x, list)
                             else decode_value(key, x, overrides))
                       for x in value]
        else:
            decoded = decode_value(key, value, overrides)
        out[name] = decoded
        # 证件号附加籍贯/签发地区（中文）
        if key in CARD_FIELDS and isinstance(value, str):
            area = decode_id_address(value)
            if area:
                out[name + "地区"] = area
        # 内部机构码附加说明
        if key in AREA_FIELDS and isinstance(value, str):
            out[name] = decode_area(value)
    return out


def decode_tree(data, overrides=None):
    """递归解码任意 JSON 结构（dict/list/标量）。不改原对象。"""
    if isinstance(data, dict):
        return decode_record(data, True, overrides)
    if isinstance(data, list):
        return [decode_tree(x, overrides) for x in data]
    return data


def humanize(data, overrides=None):
    """decode_tree 的别名。"""
    return decode_tree(data, overrides)


if __name__ == "__main__":
    import json
    sample = {
        "customerName": "测试", "roleStr": "01", "relationType": 3,
        "gender": 2, "certificatesType": "01",
        "insurerCardNo": "610112199001010011",
        "customerPolicyRelList": [{"customerId": "x", "roleStr": "02"}],
        "hostingStatus": 1, "belongToAreaCenterCode": "1451000000",
        "starFlag": "N",
    }
    print(json.dumps(decode_tree(sample), ensure_ascii=False, indent=2))
