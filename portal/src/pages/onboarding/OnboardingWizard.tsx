/**
 * OnboardingWizard — Guided setup for new developers (CAB-1306)
 *
 * 4-step wizard: Choose use case -> Create app -> Subscribe -> First call
 */

import { useState, useCallback, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { StepIndicator } from '../../components/onboarding/StepIndicator';
import { ChooseUseCase } from '../../components/onboarding/steps/ChooseUseCase';
import { CreateApp } from '../../components/onboarding/steps/CreateApp';
import { SubscribeAPI } from '../../components/onboarding/steps/SubscribeAPI';
import { FirstCall } from '../../components/onboarding/steps/FirstCall';
import type { UseCase } from '../../components/onboarding/steps/ChooseUseCase';
import type { Application, API } from '../../types';
import { useAuth } from '../../contexts/AuthContext';
import { useSubscribe } from '../../hooks/useSubscriptions';
import { config } from '../../config';
import { loadNamespace } from '../../i18n';

export function OnboardingWizardPage() {
  const navigate = useNavigate();
  const { t, i18n: i18nInstance } = useTranslation('onboarding');
  const i18nEnabled = config.features.enableI18n;

  useEffect(() => {
    if (i18nEnabled) {
      const lng = i18nInstance.language;
      loadNamespace(lng, 'onboarding');
      if (lng !== 'en') loadNamespace('en', 'onboarding');
    }
  }, [i18nEnabled, i18nInstance.language]);
  const [step, setStep] = useState(0);
  const [useCase, setUseCase] = useState<UseCase>('rest-api');
  const [createdApp, setCreatedApp] = useState<Application | null>(null);
  const [selectedApi, setSelectedApi] = useState<API | null>(null);

  const { user } = useAuth();
  const demo = user?.tenant_id === 'demo-client' && useCase === 'rest-api';
  const subscribe = useSubscribe();
  const submitting = useRef(false);
  const [issue, setIssue] = useState('');

  const handleUseCaseSelect = useCallback((uc: UseCase) => {
    setUseCase(uc);
    setStep(1);
  }, []);

  const handleAppCreated = useCallback((app: Application) => {
    setCreatedApp(app);
    setStep(2);
  }, []);

  const handleApiSelected = async (api: API) => {
    if (submitting.current) return;
    if (demo) {
      if (
        !createdApp?.api_key ||
        createdApp.owner_id !== user.id ||
        createdApp.tenant_id !== api.tenantId ||
        api.id !== 'demo-api-client' ||
        api.tenantId !== user.tenant_id ||
        !api.version
      ) {
        setIssue('subscribeApi.error');
        return;
      }
      submitting.current = true;
      setIssue('');
      try {
        const { subscription, provisioningStatus } = await subscribe.mutateAsync({
          applicationId: createdApp.id,
          applicationName: createdApp.name,
          apiId: api.id,
          apiName: api.name,
          apiVersion: api.version,
          tenantId: api.tenantId,
          reconcileOwner: user.id,
        });
        if (
          subscription.applicationId !== createdApp.id ||
          subscription.apiId !== api.id ||
          subscription.tenantId !== api.tenantId ||
          subscription.apiVersion !== api.version
        ) {
          setIssue('subscribeApi.error');
          return;
        }
        if (subscription.status !== 'active' || provisioningStatus !== 'ready') {
          setIssue(
            provisioningStatus === 'failed' ? 'subscribeApi.failed' : 'subscribeApi.pending'
          );
          return;
        }
      } catch {
        setIssue('subscribeApi.error');
        return;
      } finally {
        submitting.current = false;
      }
    }
    setSelectedApi(api);
    setStep(3);
  };

  const handleSkipSubscribe = useCallback(() => {
    setStep(3);
  }, []);

  const handleFinish = useCallback(() => {
    setCreatedApp(null);
    setSelectedApi(null);
    navigate('/');
  }, [navigate]);

  return (
    <div className="max-w-4xl mx-auto px-4 py-8">
      <StepIndicator currentStep={step} />

      <div className="mt-8">
        {step === 0 && <ChooseUseCase onSelect={handleUseCaseSelect} />}
        {step === 1 && (
          <CreateApp apiKey={demo} onCreated={handleAppCreated} onBack={() => setStep(0)} />
        )}
        {step === 2 && (
          <>
            {demo && createdApp?.api_key && (
              <p className="mb-4 break-all" data-testid="onboarding-key">
                {t('firstCall.keyReminder')} <code>{createdApp.api_key}</code>
              </p>
            )}
            {issue && <p role="alert">{t(issue)}</p>}
            <SubscribeAPI
              demo={demo}
              busy={subscribe.isPending}
              onSelected={handleApiSelected}
              onBack={() => {
                setIssue('');
                setCreatedApp(null);
                setStep(1);
              }}
              onSkip={handleSkipSubscribe}
            />
          </>
        )}
        {step === 3 && (
          <FirstCall
            app={createdApp}
            selectedApi={selectedApi}
            useCase={useCase}
            onFinish={handleFinish}
          />
        )}
      </div>
    </div>
  );
}
