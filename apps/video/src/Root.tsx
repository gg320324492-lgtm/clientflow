import React from 'react';
import {Composition} from 'remotion';
import {ProductVideo} from './ProductVideo';
import {timeline} from './timeline';

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="ProductIntro"
      component={ProductVideo}
      width={timeline.width}
      height={timeline.height}
      fps={timeline.fps}
      durationInFrames={timeline.totalFrames}
    />
  );
};
