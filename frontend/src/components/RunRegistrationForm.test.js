import { describe, expect, it } from 'vitest';
import { acceptsFile, buildParameters, isExecutable } from './RunRegistrationForm';

const workflow = {
  definition_json: {
    parameter_schema: {
      reference: { type: 'string' },
      threads: { type: 'integer', minimum: 1, maximum: 16 },
      strandedness: { type: 'string', enum: ['none', 'reverse'] },
    },
    required: ['reference'],
  },
};

describe('流程参数表单', () => {
  it('按流程定义转换类型并省略空的可选参数', () => {
    expect(buildParameters(workflow, { reference: ' ref_v1 ', threads: '4', strandedness: '' })).toEqual({ reference: 'ref_v1', threads: 4 });
  });

  it('缺少必填参数或整数无效时报错', () => {
    expect(() => buildParameters(workflow, { reference: '' })).toThrow('reference');
    expect(() => buildParameters(workflow, { reference: 'x', threads: '2.5' })).toThrow('整数');
  });
});

describe('内置流程的输入过滤', () => {
  const fastqQc = {
    record_origin: 'builtin_pipeline',
    definition_json: { input_formats: ['FASTQ'], parameter_schema: { min_q30_rate: { type: 'integer' }, ratio: { type: 'number' } }, required: [] },
  };
  const simulated = { record_origin: 'teaching_simulation', definition_json: {} };

  it('只接受声明格式的本地文件', () => {
    expect(acceptsFile(fastqQc, { file_format: 'FASTQ', is_remote: false })).toBe(true);
    expect(acceptsFile(fastqQc, { file_format: 'FASTQ', is_remote: true })).toBe(false);
    expect(acceptsFile(fastqQc, { file_format: 'VCF', is_remote: false })).toBe(false);
  });

  it('教学模拟流程不限制输入', () => {
    expect(acceptsFile(simulated, { file_format: 'VCF', is_remote: true })).toBe(true);
    expect(isExecutable(simulated)).toBe(false);
    expect(isExecutable(fastqQc)).toBe(true);
  });

  it('number 类型参数转为数字', () => {
    expect(buildParameters(fastqQc, { min_q30_rate: '80', ratio: '0.5' })).toEqual({ min_q30_rate: 80, ratio: 0.5 });
    expect(() => buildParameters(fastqQc, { ratio: 'abc' })).toThrow('数字');
  });
});
