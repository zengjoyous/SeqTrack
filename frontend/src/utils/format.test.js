import { describe, expect, it } from 'vitest';
import { formatBytes, formatCheckItems, prettyJson, statusLabel } from './format';
import { positivePage, updateSearchParams } from './query';

describe('显示与查询工具', () => {
  it('按二进制单位格式化文件大小', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(1536)).toBe('1.50 KB');
    expect(formatBytes(null)).toBe('—');
  });

  it('保留有效 JSON 的原始字符串内容', () => {
    expect(prettyJson('{"threads":2}')).toBe('{\n  "threads": 2\n}');
    expect(prettyJson('not-json')).toBe('not-json');
  });

  it('更新筛选时清除页码且保留其他条件', () => {
    const current = new URLSearchParams('status=failed&page=3&page_size=20');
    const next = updateSearchParams(current, { status: 'running', search: '' }, { resetPage: true });
    expect(next.get('status')).toBe('running');
    expect(next.get('page_size')).toBe('20');
    expect(next.has('search')).toBe(false);
    expect(next.has('page')).toBe(false);
    expect(positivePage(next.get('page'))).toBe(1);
  });

  it('未知状态不被静默改写', () => {
    expect(statusLabel('custom_state')).toBe('custom_state');
  });
});

describe('日期显示', () => {
  it('仅日期的值原样显示，不做时区换算', async () => {
    const { formatDate, formatDay } = await import('./format');
    expect(formatDate('2014-05-01')).toBe('2014-05-01');
    expect(formatDay('2014')).toBe('2014');
    expect(formatDay(null)).toBe('—');
  });
});

describe('格式校验摘要', () => {
  it('把后端 format_check 转成可读条目', () => {
    expect(formatCheckItems({ format: 'FASTQ', compressed: true, records: 600, min_length: 100 })).toEqual([
      ['格式', 'FASTQ · gzip'], ['记录', '600'], ['最短读长', '100'],
    ]);
    expect(formatCheckItems({ format: 'TSV', compressed: false, is_count_matrix: true })).toEqual([['格式', 'TSV'], ['识别为', '计数矩阵']]);
    expect(formatCheckItems(null)).toEqual([]);
  });
});

describe('中英切换', () => {
  it('状态、来源和角色按语言显示', async () => {
    const { originLabel, roleLabel } = await import('./format');
    expect(statusLabel('failed', 'zh')).toBe('失败');
    expect(statusLabel('failed', 'en')).toBe('Failed');
    expect(originLabel('local_upload', 'en')).toBe('Lab upload');
    expect(roleLabel('owner', 'zh')).toBe('负责人');
    expect(roleLabel(null, 'en')).toBe('Not a member');
    expect(formatCheckItems({ format: 'VCF', records: 3 }, 'en')).toEqual([['Format', 'VCF'], ['Records', '3']]);
  });

  it('两种语言的词条完全对应', async () => {
    const { messages } = await import('../i18n/messages');
    expect(Object.keys(messages.en).sort()).toEqual(Object.keys(messages.zh).sort());
    Object.values(messages.en).forEach((text) => expect(text).toBeTruthy());
  });

  it('英文下错误按错误码翻译并保留细节', async () => {
    const { errorText, translate } = await import('../i18n');
    expect(translate('en', 'members.added', { name: 'Li' })).toBe('Li added.');
    expect(errorText('en', { code: 'OWNER_REQUIRED', message: '此操作需要项目负责人权限' })).toBe('This needs a project owner');
    expect(errorText('en', { code: 'INVALID_FILE_FORMAT', message: '第 4 行出错' })).toBe('The file failed the format check (第 4 行出错)');
    expect(errorText('zh', { code: 'OWNER_REQUIRED', message: '此操作需要项目负责人权限' })).toBe('此操作需要项目负责人权限');
    expect(errorText('en', { code: 'SOMETHING_NEW', message: '原文' })).toBe('原文');
  });
});

describe('角色权限', () => {
  it('负责人 > 维护者 > 查看者，管理员可管理任意项目成员', async () => {
    const { canManageMembers, canReview, canWrite, roleIn } = await import('../auth/permissions');
    expect(canWrite('viewer')).toBe(false);
    expect(canWrite('maintainer')).toBe(true);
    expect(canWrite('owner')).toBe(true);
    expect(canReview('maintainer')).toBe(false);
    expect(canReview('owner')).toBe(true);
    expect(canManageMembers('viewer', { system_role: 'admin' })).toBe(true);
    expect(canManageMembers('maintainer', { system_role: 'member' })).toBe(false);
    expect(roleIn({ memberships: [{ project_id: 3, role: 'owner' }] }, '3')).toBe('owner');
  });
});

describe('新建项目', () => {
  it('只有课题组长和管理员能新建项目，PI 不因此获得管理员权限', async () => {
    const { canCreateProjects, isAdmin } = await import('../auth/permissions');
    expect(canCreateProjects({ system_role: 'pi' })).toBe(true);
    expect(canCreateProjects({ system_role: 'admin' })).toBe(true);
    expect(canCreateProjects({ system_role: 'member' })).toBe(false);
    expect(canCreateProjects(null)).toBe(false);
    expect(isAdmin({ system_role: 'pi' })).toBe(false);
  });
});
