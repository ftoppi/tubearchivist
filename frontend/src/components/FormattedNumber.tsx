import { formatCompactNumber } from '../functions/formatNumbers';

type FormattedNumberProps = {
  text: string;
  number: number;
  suffix?: string;
};

const FormattedNumber = ({ text, number, suffix }: FormattedNumberProps) => {
  return (
    <p>
      {text} {formatCompactNumber(number)}
      {suffix ?? ''}
    </p>
  );
};

export default FormattedNumber;
